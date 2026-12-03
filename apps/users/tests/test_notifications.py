from smtplib import SMTPException
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import translation

from apps.users.models import Notification, User
from apps.users.notifications import notification_kind, notify, render_email
from apps.users.tests.helpers import make_user


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NotifyTests(TestCase):
    """Task 0.10: Notification row + email, in the recipient's language."""

    def test_russian_user_gets_russian_notification_and_email(self) -> None:
        user = make_user(first_name="Аружан", preferred_language=User.Language.RU)

        notification = notify(user.pk, "users/welcome")

        self.assertEqual(notification.user, user)
        self.assertEqual(notification.kind, Notification.Kind.SYSTEM)
        self.assertEqual(notification.title, "Добро пожаловать в KBTU CampusHub")
        self.assertIn("Здравствуйте, Аружан!", notification.body)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, notification.title)
        self.assertEqual(mail.outbox[0].body, notification.body)
        self.assertEqual(mail.outbox[0].to, [user.email])

    def test_three_languages(self) -> None:
        titles = set()
        for code in User.Language.values:
            user = make_user(email=f"{code}@kbtu.kz", preferred_language=code)
            titles.add(notify(user.pk, "users/welcome").title)
        self.assertEqual(len(titles), 3)

    def test_language_is_switched_back(self) -> None:
        user = make_user(preferred_language=User.Language.KK)
        with translation.override("en"):
            notify(user.pk, "users/welcome")
            self.assertEqual(translation.get_language(), "en")

    def test_in_app_only(self) -> None:
        user = make_user()
        notify(user.pk, "users/welcome", email=False)
        self.assertEqual(Notification.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_nobody_to_notify(self) -> None:
        gone = make_user(email="gone@kbtu.kz")
        gone.soft_delete()
        inactive = make_user(email="off@kbtu.kz", is_active=False)

        for user_id in (gone.pk, inactive.pk, 999_999):
            self.assertIsNone(notify(user_id, "users/welcome"))
        self.assertFalse(Notification.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_smtp_error_leaves_no_row_so_a_retry_does_not_duplicate(self) -> None:
        user = make_user()
        with patch("apps.users.notifications.send_mail", side_effect=SMTPException):
            with self.assertRaises(SMTPException):
                notify(user.pk, "users/welcome")
        self.assertFalse(Notification.objects.exists())

        notify(user.pk, "users/welcome")  # what the Celery retry does
        self.assertEqual(Notification.objects.count(), 1)

    def test_kind_comes_from_the_template_folder(self) -> None:
        self.assertEqual(notification_kind("events/reminder"), Notification.Kind.EVENTS)
        self.assertEqual(notification_kind("tutoring/booking"), Notification.Kind.TUTORING)
        self.assertEqual(notification_kind("users/welcome"), Notification.Kind.SYSTEM)

    def test_render_email_splits_subject_and_body(self) -> None:
        subject, body = render_email(
            "users/otp", {"user": make_user(), "code": "123456", "minutes": 5}, "en"
        )
        self.assertEqual(subject, "Your KBTU CampusHub verification code")
        self.assertIn("123456", body)
        self.assertNotIn("\n\n\n", body)
