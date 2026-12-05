from django.apps import AppConfig


class OutingsConfig(AppConfig):
    name = "outings"

    def ready(self):
        from . import signals  # noqa: F401  (connects the profile signal)
