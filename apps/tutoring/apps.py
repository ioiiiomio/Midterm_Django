from django.apps import AppConfig


class TutoringConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tutoring"

    def ready(self) -> None:
        from apps.tutoring import signals  # noqa: F401
