from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import PASSWORD, make_user


class UserModelTests(TestCase):
    def test_superuser_is_verified_admin(self) -> None:
        admin = User.objects.create_superuser(
            email="admin@kbtu.kz", password=PASSWORD, first_name="A", last_name="B"
        )

        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertTrue(admin.is_email_verified)

    def test_new_user_defaults(self) -> None:
        user = User.objects.create_user(
            email="new@kbtu.kz", password=PASSWORD, first_name="A", last_name="B"
        )

        self.assertEqual(user.preferred_language, User.Language.EN)
        self.assertFalse(user.is_email_verified)

    def test_manager_active_hides_soft_deleted_users(self) -> None:
        kept = make_user()
        gone = make_user(email="gone@kbtu.kz")
        gone.soft_delete()

        self.assertQuerySetEqual(User.objects.active(), [kept])
        self.assertQuerySetEqual(User.objects.deleted(), [gone])


class StudentProfileTests(TestCase):
    def test_student_can_have_profile(self) -> None:
        profile = StudentProfile(
            user=make_user(), student_id="23B031234", faculty="SITE", year_of_study=2
        )

        profile.full_clean()

    def test_tutor_cannot_have_student_profile(self) -> None:
        profile = StudentProfile(
            user=make_user(role=User.Role.TUTOR),
            student_id="23B031234",
            faculty="SITE",
            year_of_study=2,
        )

        with self.assertRaises(ValidationError):
            profile.full_clean()

    def test_year_of_study_range(self) -> None:
        profile = StudentProfile(
            user=make_user(), student_id="23B031234", faculty="SITE", year_of_study=5
        )

        with self.assertRaises(ValidationError):
            profile.full_clean()


class NotificationTests(TestCase):
    def test_mark_read(self) -> None:
        notification = Notification.objects.create(user=make_user(), title="Hello")
        self.assertFalse(notification.is_read)

        notification.mark_read()
        first_read_at = notification.read_at
        notification.mark_read()

        self.assertTrue(notification.is_read)
        self.assertEqual(notification.read_at, first_read_at)
