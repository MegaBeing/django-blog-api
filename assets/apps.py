from django.apps import AppConfig


class AssetsConfig(AppConfig):
    default_auto_field = 'django_mongodb_backend.fields.ObjectIdAutoField'
    name = 'assets'

    def ready(self):
        from . import signals  # noqa: F401
