from smtplib import SMTPException

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from .models import NotificationDelivery


@shared_task(autoretry_for=(SMTPException, OSError), retry_backoff=True, max_retries=5)
def deliver_notification(delivery_id: int) -> None:
    with transaction.atomic():
        delivery = (
            NotificationDelivery.objects.select_for_update()
            .select_related("notification")
            .filter(pk=delivery_id)
            .first()
        )
        if delivery is None or delivery.sent_at:
            return
        note = delivery.notification
        email = EmailMessage(
            note.title,
            note.body,
            settings.DEFAULT_FROM_EMAIL,
            [delivery.recipient],
            headers={"Message-ID": f"<campushub-notification-{delivery.pk}@campushub.local>"},
        )
        email.send(fail_silently=False)
        delivery.sent_at = timezone.now()
        delivery.save(update_fields=["sent_at", "updated_at"])


@shared_task
def dispatch_pending() -> None:
    for pk in NotificationDelivery.objects.filter(sent_at=None).values_list("pk", flat=True):
        transaction.on_commit(lambda delivery_id=pk: deliver_notification.delay(delivery_id))
