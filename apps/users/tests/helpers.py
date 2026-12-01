from typing import Any

from rest_framework_simplejwt.tokens import RefreshToken

from apps.users.models import User
from settings.celery import app as celery_app


PASSWORD = "Campus-Hub-2026!"


def make_user(email: str = "student@kbtu.kz", **kwargs: Any) -> User:

    kwargs.setdefault("is_email_verified", True)
    return User.objects.create_user(
        email=email,
        password=PASSWORD,
        first_name=kwargs.pop("first_name", "Mio"),
        last_name=kwargs.pop("last_name", "Ioiiio"),
        **kwargs,
    )


def make_admin(email: str = "admin@kbtu.kz") -> User:
    return make_user(email=email, role=User.Role.ADMIN)


def bearer(user: User) -> str:
    return f"Bearer {RefreshToken.for_user(user).access_token}"


class CeleryEagerMixin:

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._celery_eager = celery_app.conf.task_always_eager
        cls._celery_propagates = celery_app.conf.task_eager_propagates
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

    @classmethod
    def tearDownClass(cls) -> None:
        celery_app.conf.task_always_eager = cls._celery_eager
        celery_app.conf.task_eager_propagates = cls._celery_propagates
        super().tearDownClass()
