import re

from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.cache import make_key
from apps.abstracts.testing import (
    ClearRateLimitsMixin,
    FrozenRateLimitClockMixin,
    RedisTestMixin,
    clear_rate_limits,
)
from apps.users.cache import issue_otp, issue_password_reset_token
from apps.users.models import User
from apps.users.tests.helpers import PASSWORD, CeleryEagerMixin, make_user


def otp_key(email: str) -> str:
    return make_key("users", "otp", email)


def clear_otp(email: str) -> None:
    cache.delete_many(
        [
            otp_key(email),
            make_key("users", "otp_attempts", email),
            make_key("users", "otp_cooldown", email),
        ]
    )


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

    def test_register_cannot_choose_admin_role(self) -> None:
        response = self.client.post(self.url, self.payload(role="admin"), format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("role", response.data["errors"])

    def test_register_rejects_mismatched_passwords(self) -> None:
        response = self.client.post(
            self.url, self.payload(password_confirm="Other-Pass-2026!"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password_confirm", response.data["errors"])

    def test_register_rejects_existing_email_in_any_case(self) -> None:
        make_user(email="new.student@kbtu.kz")

        response = self.client.post(self.url, self.payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("email", response.data["errors"])

    def test_register_rejects_weak_password(self) -> None:
        response = self.client.post(
            self.url, self.payload(password="12345678", password_confirm="12345678"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class RegisterWithEmailTests(CeleryEagerMixin, RedisTestMixin, APITestCase):
    url = reverse("users_api:auth-register")
    email = "new.student@kbtu.kz"

    def setUp(self) -> None:
        super().setUp()
        clear_otp(self.email)

    def test_register_creates_unverified_user_and_emails_a_code(self) -> None:
        payload = {
            "email": "New.Student@KBTU.kz",
            "first_name": "Aru",
            "last_name": "Sadykova",
            "role": "student",
            "preferred_language": "kz",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        }
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn("password", response.data)
        user = User.objects.get()
        self.assertEqual(user.email, self.email)
        self.assertEqual(user.preferred_language, "kk")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.is_email_verified)

        self.assertEqual(len(mail.outbox), 1)
        code = cache.get(otp_key(self.email))
        self.assertRegex(code, r"^\d{6}$")
        self.assertIn(code, mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].to, [self.email])
        self.assertIn("KBTU CampusHub", mail.outbox[0].subject)
        self.assertLessEqual(cache.ttl(otp_key(self.email)), 5 * 60)


class LoginApiTests(ClearRateLimitsMixin, APITestCase):
    login_url = reverse("users_api:auth-login")
    me_url = reverse("users_api:user-me")

    def setUp(self) -> None:
        super().setUp()
        self.user = make_user(preferred_language=User.Language.RU)

    def login(self, email: str = "student@kbtu.kz", password: str = PASSWORD) -> dict:
        return self.client.post(
            self.login_url, {"email": email, "password": password}, format="json"
        )

    def test_login_returns_tokens_and_user(self) -> None:
        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user"]["email"], "student@kbtu.kz")
        self.assertEqual(response.data["user"]["preferred_language"], "ru")

    def test_login_email_is_case_insensitive(self) -> None:
        self.assertEqual(self.login(email="STUDENT@kbtu.kz").status_code, status.HTTP_200_OK)

    def test_login_wrong_password(self) -> None:
        response = self.login(password="wrong-password")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_soft_deleted_user_cannot_log_in(self) -> None:
        self.user.soft_delete()

        self.assertEqual(self.login().status_code, status.HTTP_401_UNAUTHORIZED)

    def test_unverified_user_cannot_log_in(self) -> None:
        make_user(email="new@kbtu.kz", is_email_verified=False)

        response = self.login(email="new@kbtu.kz")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["detail"].code, "email_not_verified")

    def test_unverified_superuser_can_log_in(self) -> None:
        superuser = User.objects.create_superuser(
            email="root@kbtu.kz", password=PASSWORD, first_name="A", last_name="B"
        )
        User.objects.filter(pk=superuser.pk).update(is_email_verified=False)

        self.assertEqual(self.login(email="root@kbtu.kz").status_code, status.HTTP_200_OK)

    def test_login_works_with_an_old_invalid_token_in_the_header(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION="Bearer expired.or.broken")

        self.assertEqual(self.login().status_code, status.HTTP_200_OK)

    def test_me_requires_token(self) -> None:
        self.assertEqual(self.client.get(self.me_url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_with_token(self) -> None:
        access = self.login().data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        response = self.client.get(self.me_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.user.pk)


class TokenLifecycleTests(RedisTestMixin, APITestCase):
    login_url = reverse("users_api:auth-login")
    refresh_url = reverse("users_api:auth-refresh")
    logout_url = reverse("users_api:auth-logout")

    def setUp(self) -> None:
        super().setUp()
        make_user()
        response = self.client.post(
            self.login_url, {"email": "student@kbtu.kz", "password": PASSWORD}, format="json"
        )
        self.refresh = response.data["refresh"]
        self.access = response.data["access"]

    def use_refresh(self, token: str) -> dict:
        return self.client.post(self.refresh_url, {"refresh": token}, format="json")

    def test_refresh_returns_new_tokens(self) -> None:
        response = self.use_refresh(self.refresh)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

    def test_rotated_refresh_token_cannot_be_reused(self) -> None:
        self.use_refresh(self.refresh)

        self.assertEqual(self.use_refresh(self.refresh).status_code, 401)

    def test_refresh_token_is_rejected_after_logout(self) -> None:
        response = self.client.post(self.logout_url, {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        response = self.use_refresh(self.refresh)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_access_token_is_rejected_after_logout(self) -> None:
        me_url = reverse("users_api:user-me")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.access}")
        self.assertEqual(self.client.get(me_url).status_code, status.HTTP_200_OK)

        response = self.client.post(self.logout_url, {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.assertEqual(self.client.get(me_url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_with_a_broken_access_token_still_works(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not-a-token")
        response = self.client.post(self.logout_url, {"refresh": self.refresh}, format="json")

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_logout_without_access_token_still_works(self) -> None:
        response = self.client.post(self.logout_url, {"refresh": self.refresh}, format="json")

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_broken_refresh_token_is_401_not_500(self) -> None:
        self.assertEqual(self.use_refresh("broken").status_code, 401)
        response = self.client.post(self.logout_url, {"refresh": "broken"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_blacklist_entry_expires_with_the_token(self) -> None:
        from rest_framework_simplejwt.tokens import RefreshToken

        self.client.post(self.logout_url, {"refresh": self.refresh}, format="json")

        jti = RefreshToken(self.refresh, verify=False)["jti"]
        ttl = cache.ttl(make_key("users", "jwt_bl", jti))
        self.assertGreater(ttl, 6 * 24 * 60 * 60)  # ~7 days left on a fresh token
        self.assertLessEqual(ttl, 7 * 24 * 60 * 60)


class VerifyOtpTests(RedisTestMixin, APITestCase):
    url = reverse("users_api:auth-verify-otp")
    email = "new@kbtu.kz"

    def setUp(self) -> None:
        super().setUp()
        clear_otp(self.email)
        self.user = make_user(email=self.email, is_email_verified=False)
        self.code = issue_otp(self.email)

    def verify(self, code: str, email: str | None = None) -> dict:
        return self.client.post(
            self.url, {"email": email or self.email, "code": code}, format="json"
        )

    def wrong_code(self) -> str:
        return "000000" if self.code != "000000" else "111111"

    def test_right_code_confirms_the_email(self) -> None:
        response = self.verify(self.code, email="NEW@kbtu.kz")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)
        self.assertIsNone(cache.get(otp_key(self.email)))  # single use

    def test_wrong_code(self) -> None:
        response = self.verify(self.wrong_code())

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["code"], "otp_wrong")

    def test_expired_code(self) -> None:
        cache.delete(otp_key(self.email))  # what Redis does after 5 min

        response = self.verify(self.code)

        self.assertEqual(response.data["code"], "otp_expired")
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_sixth_wrong_try_deletes_the_code(self) -> None:
        for _ in range(5):
            self.assertEqual(self.verify(self.wrong_code()).data["code"], "otp_wrong")
            clear_rate_limits()  # 5 calls/min per IP; here we test the code tries

        response = self.verify(self.wrong_code())

        self.assertEqual(response.data["code"], "otp_locked")
        clear_rate_limits()  # 5 calls/min per IP; here we test the code tries
        self.assertEqual(self.verify(self.code).data["code"], "otp_expired")

    def test_unknown_email_looks_like_expired(self) -> None:
        response = self.verify(self.code, email="nobody@kbtu.kz")

        self.assertEqual(response.data["code"], "otp_expired")

    def test_code_format(self) -> None:
        self.assertEqual(self.verify("12ab").status_code, status.HTTP_400_BAD_REQUEST)

    def test_rate_limit(self) -> None:
        for _ in range(5):
            self.verify(self.wrong_code())

        self.assertEqual(self.verify(self.code).status_code, 429)


class ResendOtpTests(CeleryEagerMixin, RedisTestMixin, APITestCase):
    url = reverse("users_api:auth-resend-otp")
    email = "new@kbtu.kz"

    def setUp(self) -> None:
        super().setUp()
        clear_otp(self.email)
        self.user = make_user(email=self.email, is_email_verified=False)

    def resend(self, email: str | None = None) -> dict:
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {"email": email or self.email}, format="json")

    def test_sends_a_new_code(self) -> None:
        old = issue_otp(self.email)

        response = self.resend()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        new = cache.get(otp_key(self.email))
        self.assertIn(new, mail.outbox[0].body)
        if new != old:
            self.assertNotIn(old, mail.outbox[0].body)

    def test_cooldown_60_seconds(self) -> None:
        self.resend()

        response = self.resend()

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertLessEqual(int(response["Retry-After"]), 60)
        self.assertEqual(len(mail.outbox), 1)

    def test_same_answer_for_unknown_and_verified_emails(self) -> None:
        make_user(email="done@kbtu.kz")
        clear_otp("done@kbtu.kz")
        clear_otp("nobody@kbtu.kz")

        for email in ("done@kbtu.kz", "nobody@kbtu.kz"):
            self.assertEqual(self.resend(email).status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)


class PasswordResetTests(CeleryEagerMixin, RedisTestMixin, APITestCase):
    request_url = reverse("users_api:auth-password-reset-request")
    confirm_url = reverse("users_api:auth-password-reset-confirm")
    new_password = "Brand-New-Pass-77"

    def setUp(self) -> None:
        super().setUp()
        self.user = make_user(preferred_language=User.Language.RU)

    def confirm(self, token: str) -> dict:
        return self.client.post(
            self.confirm_url,
            {
                "token": token,
                "new_password": self.new_password,
                "new_password_confirm": self.new_password,
            },
            format="json",
        )

    def test_request_emails_a_token_that_works_once(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.request_url, {"email": "Student@kbtu.kz"}, format="json"
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        token = re.search(r"^[\w-]{40,}$", mail.outbox[0].body, re.MULTILINE).group()

        self.assertEqual(self.confirm(token).status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))

        response = self.confirm(token)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["code"], "reset_token_invalid")

    def test_unknown_email_gets_the_same_answer_and_no_email(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.request_url, {"email": "nobody@kbtu.kz"}, format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

    def test_weak_new_password(self) -> None:
        token = issue_password_reset_token(self.user.pk)

        response = self.client.post(
            self.confirm_url,
            {"token": token, "new_password": "123", "new_password_confirm": "123"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("new_password", response.data["errors"])


class AuthRateLimitTests(FrozenRateLimitClockMixin, RedisTestMixin, APITestCase):
    def test_login_10_per_minute_per_ip(self) -> None:
        url = reverse("users_api:auth-login")
        body = {"email": "nobody@kbtu.kz", "password": "wrong"}
        for _ in range(10):
            self.assertEqual(self.client.post(url, body, format="json").status_code, 401)

        response = self.client.post(url, body, format="json")

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response)

    def test_register_5_per_minute_per_ip(self) -> None:
        url = reverse("users_api:auth-register")
        for _ in range(5):
            self.client.post(url, {}, format="json")

        self.assertEqual(self.client.post(url, {}, format="json").status_code, 429)
