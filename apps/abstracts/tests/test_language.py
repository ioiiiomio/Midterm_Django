from django.contrib.auth import SESSION_KEY
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import translation
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.middleware import (
    SOURCE_DEFAULT,
    SOURCE_HEADER,
    SOURCE_QUERY,
    SOURCE_USER,
    UserLanguageMiddleware,
    normalize_language,
)
from apps.abstracts.testing import RedisTestMixin
from apps.users.cache import language_key
from apps.users.models import User
from apps.users.tests.helpers import bearer, make_user


ADMIN_ONLY = {
    "en": "Only administrators can do this.",
    "ru": "Это действие доступно только администраторам.",
    "kk": "Бұл әрекетті тек әкімшілер орындай алады.",
}


def echo_language(request: HttpRequest) -> HttpResponse:
    """Stand-in view: answers with the active language and where it came from."""
    return HttpResponse(f"{translation.get_language()}|{request.language_source}")


class NormalizeLanguageTests(TestCase):
    def test_codes(self) -> None:
        self.assertEqual(normalize_language("RU"), "ru")
        self.assertEqual(normalize_language("ru-RU"), "ru")
        self.assertEqual(normalize_language("kz"), "kk")
        self.assertEqual(normalize_language("kk_KZ"), "kk")
        self.assertIsNone(normalize_language("de"))
        self.assertIsNone(normalize_language(""))
        self.assertIsNone(normalize_language(None))


class ResolutionOrderTests(RedisTestMixin, TestCase):
    """Every step of: ?lang= > preferred_language > Accept-Language > en."""

    def setUp(self) -> None:
        super().setUp()
        self.factory = RequestFactory()
        self.middleware = UserLanguageMiddleware(echo_language)
        self.user = make_user(preferred_language=User.Language.RU)
        cache.delete(language_key(self.user.pk))

    def call(self, path: str = "/", **headers: str) -> tuple[str, str, HttpResponse]:
        response = self.middleware(self.factory.get(path, headers=headers))
        language, source = response.content.decode().split("|")
        return language, source, response

    def test_default_is_english(self) -> None:
        self.assertEqual(self.call()[:2], ("en", SOURCE_DEFAULT))

    def test_accept_language(self) -> None:
        self.assertEqual(self.call(accept_language="kk-KZ,ru;q=0.8")[:2], ("kk", SOURCE_HEADER))

    def test_accept_language_skips_unsupported(self) -> None:
        result = self.call(accept_language="de,fr;q=0.9,ru;q=0.5")
        self.assertEqual(result[:2], ("ru", SOURCE_HEADER))

    def test_accept_language_kz_alias(self) -> None:
        self.assertEqual(self.call(accept_language="kz")[0], "kk")

    def test_user_language_beats_header(self) -> None:
        result = self.call(authorization=bearer(self.user), accept_language="kk")
        self.assertEqual(result[:2], ("ru", SOURCE_USER))

    def test_query_beats_user_language(self) -> None:
        result = self.call("/?lang=kz", authorization=bearer(self.user), accept_language="en")
        self.assertEqual(result[:2], ("kk", SOURCE_QUERY))

    def test_unsupported_query_is_ignored(self) -> None:
        result = self.call("/?lang=de", authorization=bearer(self.user))
        self.assertEqual(result[:2], ("ru", SOURCE_USER))

    def test_invalid_token_falls_back_to_header(self) -> None:
        result = self.call(authorization="Bearer not-a-jwt", accept_language="kk")
        self.assertEqual(result[:2], ("kk", SOURCE_HEADER))

    def test_wrong_auth_type_is_ignored(self) -> None:
        self.assertEqual(self.call(authorization="Basic abc")[:2], ("en", SOURCE_DEFAULT))

    def test_deleted_user_token_is_ignored(self) -> None:
        token = bearer(self.user)
        self.user.soft_delete()
        cache.delete(language_key(self.user.pk))
        self.assertEqual(self.call(authorization=token)[:2], ("en", SOURCE_DEFAULT))

    def test_session_user_for_template_pages(self) -> None:
        request = self.factory.get("/")
        request.session = {SESSION_KEY: str(self.user.pk)}
        response = self.middleware(request)
        self.assertEqual(response.content.decode(), f"ru|{SOURCE_USER}")

    def test_content_language_header(self) -> None:
        response = self.call(accept_language="ru")[2]
        self.assertEqual(response["Content-Language"], "ru")
        self.assertIn("Accept-Language", response["Vary"])

    def test_cache_hit_makes_no_db_query(self) -> None:
        token = bearer(self.user)
        with self.assertNumQueries(1):  # first request: Redis miss -> DB, then cached
            self.call(authorization=token)
        self.assertEqual(cache.get(language_key(self.user.pk)), "ru")
        with self.assertNumQueries(0):
            self.assertEqual(self.call(authorization=token)[0], "ru")

    def test_language_is_reset_after_the_request(self) -> None:
        translation.activate("en")
        self.call("/?lang=kk")
        self.assertEqual(translation.get_language(), "en")


class ApiLanguageTests(RedisTestMixin, APITestCase):
    """Done when: the same request answers in EN / RU / KK from the saved language only."""

    def setUp(self) -> None:
        super().setUp()
        self.users_url = reverse("users_api:user-list")

    def test_same_request_in_three_languages(self) -> None:
        for code, message in ADMIN_ONLY.items():
            with self.subTest(language=code):
                user = make_user(email=f"{code}@kbtu.kz", preferred_language=code)
                cache.delete(language_key(user.pk))

                response = self.client.get(self.users_url, HTTP_AUTHORIZATION=bearer(user))

                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(response.data["detail"], message)
                self.assertEqual(response.data["code"], "permission_denied")
                self.assertEqual(response["Content-Language"], code)

    def test_set_language_switches_the_next_response(self) -> None:
        user = make_user(preferred_language=User.Language.EN)
        token = bearer(user)
        self.client.get(self.users_url, HTTP_AUTHORIZATION=token)  # warm the cache
        self.assertEqual(cache.get(language_key(user.pk)), "en")

        with self.captureOnCommitCallbacks(execute=True):
            changed = self.client.post(
                reverse("users_api:user-set-language"),
                {"language": "kz"},
                format="json",
                HTTP_AUTHORIZATION=token,
            )
        self.assertEqual(changed.status_code, status.HTTP_200_OK)
        self.assertEqual(changed["Content-Language"], "kk")
        self.assertEqual(changed.data["role_display"], "Студент")
        self.assertIsNone(cache.get(language_key(user.pk)))  # cleared, not stale "en"

        response = self.client.get(self.users_url, HTTP_AUTHORIZATION=token)
        self.assertEqual(response.data["detail"], ADMIN_ONLY["kk"])

    def test_register_errors_use_the_chosen_language(self) -> None:
        response = self.client.post(
            reverse("users_api:auth-register"),
            {
                "email": "new@kbtu.kz",
                "first_name": "Aru",
                "last_name": "S",
                "preferred_language": "ru",
                "password": "Campus-Hub-2026!",
                "password_confirm": "something-else-2026!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response["Content-Language"], "ru")
        self.assertEqual(response.data["errors"]["password_confirm"], ["Пароли не совпадают."])
