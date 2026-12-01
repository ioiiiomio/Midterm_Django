from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.testing import ClearRateLimitsMixin
from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import PASSWORD, make_user


class RegisterApiTests(ClearRateLimitsMixin, APITestCase):
    url = reverse("users_api:auth-register")

    def payload(self, **overrides: object) -> dict:
        data = {
            "email": "New.Student@KBTU.kz",
            "first_name": "Aru",
            "last_name": "Sadykova",
            "role": "student",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        }
        data.update(overrides)
        return data

    def test_register_creates_user_with_lowercase_email(self) -> None:
        response = self.client.post(self.url, self.payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get()
        self.assertEqual(user.email, "new.student@kbtu.kz")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.is_email_verified)
        self.assertNotIn("password", response.data)

    def test_register_cannot_choose_admin_role(self) -> None:
        response = self.client.post(self.url, self.payload(role="admin"), format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("role", response.data)

    def test_register_rejects_mismatched_passwords(self) -> None:
        response = self.client.post(
            self.url, self.payload(password_confirm="Other-Pass-2026!"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password_confirm", response.data)

    def test_register_rejects_existing_email_in_any_case(self) -> None:
        make_user(email="new.student@kbtu.kz")

        response = self.client.post(self.url, self.payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("email", response.data)

    def test_register_rejects_weak_password(self) -> None:
        response = self.client.post(
            self.url, self.payload(password="12345678", password_confirm="12345678"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class LoginApiTests(ClearRateLimitsMixin, APITestCase):
    login_url = reverse("users_api:auth-login")
    refresh_url = reverse("users_api:auth-refresh")
    me_url = reverse("users_api:user-me")

    def setUp(self) -> None:
        super().setUp()
        self.user = make_user(preferred_language=User.Language.RU)

    def login(self, email: str = "student@kbtu.kz", password: str = PASSWORD) -> dict:
        response = self.client.post(
            self.login_url, {"email": email, "password": password}, format="json"
        )
        return response

    def test_login_returns_tokens_and_user(self) -> None:
        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user"]["email"], "student@kbtu.kz")
        self.assertEqual(response.data["user"]["preferred_language"], "ru")

    def test_login_email_is_case_insensitive(self) -> None:
        response = self.login(email="STUDENT@kbtu.kz")

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_login_wrong_password(self) -> None:
        response = self.login(password="wrong-password")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_soft_deleted_user_cannot_log_in(self) -> None:
        self.user.soft_delete()

        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_login_works_with_an_old_invalid_token_in_the_header(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION="Bearer expired.or.broken")

        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_refresh_returns_new_tokens(self) -> None:
        refresh = self.login().data["refresh"]

        response = self.client.post(self.refresh_url, {"refresh": refresh}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

    def test_me_requires_token(self) -> None:
        response = self.client.get(self.me_url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_with_token(self) -> None:
        access = self.login().data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        response = self.client.get(self.me_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.user.pk)

    def test_unverified_user_cannot_log_in(self) -> None:
        make_user(email="new@kbtu.kz", is_email_verified=False)

        response = self.login(email="new@kbtu.kz")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["detail"].code, "email_not_verified")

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
