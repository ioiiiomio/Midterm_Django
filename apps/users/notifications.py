"""One way to tell a user something (task 0.10).

    notify(user_id, "events/reminder", {"event": event.title, "starts": "12 Dec, 18:00"})

does three things:
  1. switches to the user's preferred_language while rendering, then switches back
  2. creates a Notification row (title + body) - shown in the app
  3. sends the same text by email through Django's email backend (Mailpit in Docker)

Templates: templates/emails/<kind>.txt inside your app, e.g.
apps/events/templates/emails/events/reminder.txt. First line = subject / title,
the rest = body. Use {% translate %} / {% blocktranslate %} so it can be translated.

Call it from a Celery task (it sends email, 1-3 s). The row and the email are in one
transaction: if SMTP fails the row is rolled back, so when Celery retries the task
the user doesn't get two notifications.
"""

from typing import Any

from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import translation

from apps.users.models import Notification, User


def render_email(kind: str, context: dict[str, Any], language: str) -> tuple[str, str]:
    """Render templates/emails/<kind>.txt in the given language -> (subject, body)."""
    with translation.override(language):
        text = render_to_string(f"emails/{kind}.txt", context).strip()
    subject, _newline, body = text.partition("\n")
    return subject.strip(), body.strip()


def notification_kind(kind: str) -> str:
    """'events/reminder' -> Notification.Kind.EVENTS; unknown apps -> SYSTEM."""
    app = kind.split("/", 1)[0]
    return app if app in Notification.Kind.values else Notification.Kind.SYSTEM


def recipient(user_id: int) -> User | None:
    """Only active, not deleted accounts get anything."""
    return User.objects.active().filter(pk=user_id, is_active=True).first()


def email_user(user: User, kind: str, context: dict[str, Any]) -> None:
    """Email only, no Notification row. For OTP codes and password resets: the user
    can't open the app yet, and a code shouldn't stay in a list in the app."""
    subject, body = render_email(kind, {"user": user, **context}, user.preferred_language)
    send_mail(subject, body, None, [user.email])


def notify(
    user_id: int, kind: str, context: dict[str, Any] | None = None, *, email: bool = True
) -> Notification | None:
    """Notification row + email in the user's language. Returns None for a missing,
    deleted or deactivated user (nobody to tell)."""
    user = recipient(user_id)
    if user is None:
        return None

    subject, body = render_email(kind, {"user": user, **(context or {})}, user.preferred_language)
    with transaction.atomic():
        notification = Notification.objects.create(
            user=user, kind=notification_kind(kind), title=subject, body=body
        )
        if email:
            send_mail(subject, body, None, [user.email])
    return notification
