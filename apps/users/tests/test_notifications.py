from smtplib import SMTPException
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings

from apps.users.models import Notification, NotificationDelivery, User
from apps.users.notification_tasks import deliver_notification
from apps.users.notifications import notify


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    TEMPLATES=[
        {
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "OPTIONS": {
                "loaders": [
                    ("django.template.loaders.locmem.Loader", {"emails/test.txt": "Subject\nBody"})
                ]
            },
        }
    ],
)
class NotificationTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(email="notify@kbtu.kz")

    @patch("apps.users.notification_tasks.deliver_notification.delay")
    def test_dedup_and_on_commit(self, delay: object) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            one = notify(self.user.pk, "test", {"_dedup_key": "business:1"})
            two = notify(self.user.pk, "test", {"_dedup_key": "business:1"})
        self.assertEqual(one.pk, two.pk)
        self.assertEqual(Notification.objects.count(), 1)
        self.assertEqual(delay.call_count, 1)
        delivery = NotificationDelivery.objects.get()
        deliver_notification(delivery.pk)
        deliver_notification(delivery.pk)
        self.assertEqual(len(mail.outbox), 1)

    @patch("apps.users.notification_tasks.deliver_notification.delay")
    def test_smtp_retry_keeps_one_notification(self, delay: object) -> None:
        notify(self.user.pk, "test", {"_dedup_key": "business:2"})
        delivery = NotificationDelivery.objects.get()
        with patch("apps.users.notification_tasks.EmailMessage.send", side_effect=SMTPException):
            with self.assertRaises(SMTPException):
                deliver_notification.run(delivery.pk)
        deliver_notification.run(delivery.pk)
        deliver_notification.run(delivery.pk)
        self.assertEqual(Notification.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
