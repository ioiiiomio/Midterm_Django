from typing import Any

from django.db import transaction
from django.template.loader import render_to_string
from django.utils import translation

from .models import Notification, NotificationDelivery, User


def notify(user_id: int, kind: str, context: dict[str, Any]) -> Notification | None:
    """Create a localized notification and durable email, enqueue only after commit.

    Optional context['_dedup_key'] must identify one business occurrence and recipient.
    Templates contain a subject on the first line and a body on subsequent lines.
    """
    from .notification_tasks import deliver_notification

    with transaction.atomic():
        user = User.objects.active().filter(pk=user_id, is_active=True).first()
        if user is None:
            return None
        key = context.get("_dedup_key")
        if key:
            # Serialize retries for this recipient, including concurrent producers.
            User.objects.select_for_update().get(pk=user.pk)
            previous = NotificationDelivery.objects.filter(dedup_key=key).first()
            if previous:
                return previous.notification
        with translation.override(user.preferred_language):
            rendered = render_to_string(f"emails/{kind}.txt", context).strip()
        subject, _, body = rendered.partition("\n")
        notification = Notification.objects.create(
            user=user, kind=context.get("app", "system"), title=subject, body=body.strip()
        )
        delivery = NotificationDelivery.objects.create(
            notification=notification, recipient=user.email, dedup_key=key
        )
        transaction.on_commit(lambda: deliver_notification.delay(delivery.pk), robust=True)
        return notification
