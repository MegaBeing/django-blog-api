"""Who is acting right now: the current request (set by AuditContextMiddleware), or 'system'."""

from contextvars import ContextVar

_current_request = ContextVar("audit_current_request", default=None)


def set_request(request):
    return _current_request.set(request)


def reset_request(token):
    _current_request.reset(token)


def client_ip(request):
    if request is None:
        return "-"
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR") or "-"


def describe_user(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return "anonymous"
    return f"{user.get_username()}#{user.pk}"


def current_actor():
    """(actor, ip) for log lines. Outside a request (Celery, management commands) the actor is 'system'.

    The request's user is read at log time, not when the request starts, so users authenticated
    later by DRF (token/basic auth) are seen too: DRF copies the user onto the Django request.
    """
    request = _current_request.get()
    if request is None:
        return "system", "-"
    return describe_user(getattr(request, "user", None)), client_ip(request)
