"""
Audit log: logins/logouts and create/update/delete of the content models, from any source
(API, admin, Celery tasks, management commands). Lines go to the "audit" logger, e.g.

    action=login user=alice#65f... ip=1.2.3.4 via=admin
    action=update model=blog.Post id=65f... repr="Hello" site=acme changed=title,status user=alice#65f... ip=1.2.3.4

Only field names are logged for updates, never values (post bodies, password hashes).
"""

import logging

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save
from django.dispatch import receiver

from assets.models import Asset, AssetCategory, AssetType, BulkUploadJob
from blog.models import Category, Post, Tag
from websites.models import Website

from .context import client_ip, current_actor, describe_user

log = logging.getLogger("audit")

User = get_user_model()

AUDITED_MODELS = (Website, Post, Category, Tag, Asset, AssetCategory, AssetType, BulkUploadJob, User, Group)

# Many-to-many relations whose add/remove/clear is logged.
AUDITED_M2M = {
    Post.tags.through: "tags",
    AssetCategory.types.through: "types",
    User.groups.through: "groups",
    User.user_permissions.through: "user_permissions",
    Group.permissions.through: "permissions",
}


def _quote(value, limit=80):
    text = str(value).replace("\n", " ").replace('"', "'")
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return f'"{text}"'


def _log(action, **fields):
    actor, ip = current_actor()
    fields.setdefault("user", actor)
    fields.setdefault("ip", ip)
    parts = [f"action={action}"] + [f"{k}={v}" for k, v in fields.items() if v not in (None, "")]
    log.info(" ".join(parts))


def _object_fields(instance):
    site = None
    if getattr(instance, "website_id", None):
        try:
            site = instance.website.slug
        except Exception:  # website already deleted (cascade)
            site = instance.website_id
    return {"model": instance._meta.label, "id": instance.pk, "repr": _quote(instance), "site": site}


# ---- Authentication ---------------------------------------------------------------

def _login_channel(request):
    path = getattr(request, "path", "") or ""
    if path.startswith("/admin/"):
        return "admin"
    if path.startswith("/api/auth/token"):
        return "api-token"
    if path.startswith("/api-auth/"):
        return "api-session"
    return path or "-"


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    _log("login", user=describe_user(user), ip=client_ip(request), via=_login_channel(request))


@receiver(user_logged_out)
def log_logout(sender, request, user, **kwargs):
    _log("logout", user=describe_user(user), ip=client_ip(request), via=_login_channel(request))


@receiver(user_login_failed)
def log_login_failed(sender, credentials, request=None, **kwargs):
    # `credentials` has the password already masked by Django; log only the username.
    username = credentials.get("username") or credentials.get(User.USERNAME_FIELD) or "-"
    log.warning(
        "action=login_failed username=%s ip=%s via=%s",
        _quote(username), client_ip(request), _login_channel(request),
    )


# ---- Create / update / delete -----------------------------------------------------

def _changed_fields(instance):
    """Names of editable fields that differ from the stored row (one extra query per update)."""
    try:
        old = type(instance)._base_manager.get(pk=instance.pk)
    except type(instance).DoesNotExist:
        return None
    changed = []
    for field in instance._meta.concrete_fields:
        if not field.editable or field.primary_key:
            continue  # skip derived/auto fields (content_html, updated_at, ...)
        if field.value_from_object(old) != field.value_from_object(instance):
            changed.append(field.name)
    return changed


def _is_last_login_save(sender, update_fields):
    """Django saves last_login on every login; the login line already covers that."""
    return sender is User and bool(update_fields) and set(update_fields) <= {"last_login"}


@receiver(pre_save)
def remember_changes(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or sender not in AUDITED_MODELS or instance.pk is None or instance._state.adding:
        return
    if _is_last_login_save(sender, update_fields):
        return
    instance._audit_changed = _changed_fields(instance)


@receiver(post_save)
def log_save(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw or sender not in AUDITED_MODELS or _is_last_login_save(sender, update_fields):
        return
    if created:
        _log("create", **_object_fields(instance))
        return
    changed = getattr(instance, "_audit_changed", None)
    if changed is not None:
        del instance._audit_changed
        if not changed:
            return  # saved without real changes (e.g. re-render): not worth a line
    fields = _object_fields(instance)
    fields["changed"] = ",".join(changed) if changed else None
    _log("update", **fields)


@receiver(post_delete)
def log_delete(sender, instance, **kwargs):
    if sender in AUDITED_MODELS:
        _log("delete", **_object_fields(instance))


@receiver(m2m_changed)
def log_m2m(sender, instance, action, reverse, model, pk_set, **kwargs):
    relation = AUDITED_M2M.get(sender)
    if relation is None or action not in ("post_add", "post_remove", "post_clear"):
        return
    fields = _object_fields(instance)
    fields["relation"] = relation if not reverse else f"{model._meta.label}.{relation} (reverse)"
    fields["ids"] = ",".join(str(pk) for pk in sorted(pk_set, key=str)) if pk_set else None
    _log(f"m2m_{action.removeprefix('post_')}", **fields)
