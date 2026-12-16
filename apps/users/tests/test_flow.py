"""Task 1.8: the whole account life cycle through the API, as a client would do it."""

import re

from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.cache import make_key
from apps.abstracts.testing import FrozenRateLimitClockMixin, RedisTestMixin, clear_rate_limits
from apps.users.models import Notification, User
from apps.users.tests.helpers import PASSWORD, CeleryEagerMixin, make_user


class FullAccountFlowTests(CeleryEagerMixin, RedisTestMixin, APITestCase):
    email = "flow.student@kbtu.kz"

    def post(self, name: str, body: dict, token: str | None = None):  # noqa: ANN201
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse(name), body, format="json", **headers)

    def test_register_verify_login_me_logout(self) -> None:
        # register -> OTP email
        registered = self.post(
            "users_api:auth-register",
            {
                "email": self.email,
                "first_name": "Aru",
                "last_name": "Sadykova",
                "password": PASSWORD,
                "password_confirm": PASSWORD,
            },
        )
        self.assertEqual(registered.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"\b\d{6}\b", mail.outbox[0].body).group()

        # login before verification is refused
        early = self.post("users_api:auth-login", {"email": self.email, "password": PASSWORD})
        self.assertEqual(early.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(early.data["code"], "email_not_verified")

        # verify -> welcome notification + email
        verified = self.post("users_api:auth-verify-otp", {"email": self.email, "code": code})
        self.assertEqual(verified.status_code, status.HTTP_200_OK)
        self.assertTrue(User.objects.get(email=self.email).is_email_verified)
        self.assertEqual(Notification.objects.filter(user__email=self.email).count(), 1)
        self.assertEqual(len(mail.outbox), 2)

        # login -> tokens, role and language
        clear_rate_limits()
        login = self.post("users_api:auth-login", {"email": self.email, "password": PASSWORD})
        self.assertEqual(login.status_code, status.HTTP_200_OK)
        self.assertEqual(login.data["user"]["role"], "student")
        self.assertEqual(login.data["user"]["preferred_language"], "en")
        access, refresh = login.data["access"], login.data["refresh"]

        # me + the welcome notification
        me = self.client.get(reverse("users_api:user-me"), HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(me.data["email"], self.email)
        unread = self.client.get(
            reverse("users_api:notification-unread-count"), HTTP_AUTHORIZATION=f"Bearer {access}"
        )
        self.assertEqual(unread.data, {"unread": 1})

        # logout -> the refresh token is dead
        logout = self.post("users_api:auth-logout", {"refresh": refresh})
        self.assertEqual(logout.status_code, status.HTTP_204_NO_CONTENT)
        again = self.post("users_api:auth-refresh", {"refresh": refresh})
        self.assertEqual(again.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(again.data["code"], "token_not_valid")


class ResendOtpRateLimitTests(FrozenRateLimitClockMixin, RedisTestMixin, APITestCase):
    emails = [f"r{number}@kbtu.kz" for number in (0, 1, 2, 9)]

    def setUp(self) -> None:
        super().setUp()
        cache.delete_many([make_key("users", "otp_cooldown", email) for email in self.emails])

    def test_resend_otp_3_per_minute_per_ip(self) -> None:
        url = reverse("users_api:auth-resend-otp")
        # different emails, so the 60 s per-email cooldown is not what stops us
        for number in range(3):
            response = self.client.post(url, {"email": f"r{number}@kbtu.kz"}, format="json")
            self.assertEqual(response.status_code, status.HTTP_200_OK)

        response = self.client.post(url, {"email": "r9@kbtu.kz"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(response.data["code"], "rate_limited")
        self.assertIn("Retry-After", response)


class TranslatedAuthErrorsTests(RedisTestMixin, APITestCase):
    """Task 1.7: wrong password, expired OTP and validation errors are translated.

    Before login the API can't know who is asking, so these follow ?lang= or
    Accept-Language (on purpose: see AuthViewSet.initial)."""

    def test_wrong_password(self) -> None:
        make_user(email="kk@kbtu.kz")
        response = self.client.post(
            reverse("users_api:auth-login") + "?lang=kk",
            {"email": "kk@kbtu.kz", "password": "wrong-password"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data["detail"], "Мұндай деректермен белсенді аккаунт табылмады.")
        self.assertEqual(response["Content-Language"], "kk")

    def test_expired_otp(self) -> None:
        make_user(email="ru@kbtu.kz", is_email_verified=False)
        response = self.client.post(
            reverse("users_api:auth-verify-otp"),
            {"email": "ru@kbtu.kz", "code": "123456"},
            format="json",
            HTTP_ACCEPT_LANGUAGE="ru",
        )
        self.assertEqual(response.data["code"], "otp_expired")
        self.assertEqual(
            response.data["detail"],
            "Срок действия кода истёк или код не был отправлен. Запросите новый.",
        )

    def test_validation_errors(self) -> None:
        response = self.client.post(
            reverse("users_api:auth-register"), {}, format="json", HTTP_ACCEPT_LANGUAGE="ru"
        )
        self.assertEqual(response.data["detail"], "Некоторые поля заполнены неверно.")
        self.assertEqual(response.data["errors"]["email"], ["Обязательное поле."])


class AccountSafetyTests(CeleryEagerMixin, RedisTestMixin, APITestCase):
    login_url = reverse("users_api:auth-login")

    def test_refused_login_does_not_count_as_a_login(self) -> None:
        """Otherwise purge_unverified_users would keep the account forever."""
        user = make_user(is_email_verified=False)

        response = self.client.post(
            self.login_url, {"email": user.email, "password": PASSWORD}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        user.refresh_from_db()
        self.assertIsNone(user.last_login)

    def test_new_password_makes_old_tokens_invalid(self) -> None:
        user = make_user()
        tokens = self.client.post(
            self.login_url, {"email": user.email, "password": PASSWORD}, format="json"
        ).data
        user.set_password("Other-Pass-2026!")
        user.save()

        # refresh still answers, but the new access token carries the old password's hash
        refreshed = self.client.post(
            reverse("users_api:auth-refresh"), {"refresh": tokens["refresh"]}, format="json"
        ).data
        for access in (tokens["access"], refreshed["access"]):
            me = self.client.get(
                reverse("users_api:user-me"), HTTP_AUTHORIZATION=f"Bearer {access}"
            )
            self.assertEqual(me.status_code, status.HTTP_401_UNAUTHORIZED)
