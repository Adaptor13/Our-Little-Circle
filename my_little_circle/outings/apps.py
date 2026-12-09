from django.apps import AppConfig


class OutingsConfig(AppConfig):
    name = "outings"

    def ready(self):
        from . import checks, mail, signals  # noqa: F401  (registers deploy checks; connects the profile signal)
