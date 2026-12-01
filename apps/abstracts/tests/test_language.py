from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.utils import translation
from rest_framework_simplejwt.tokens import AccessToken

from apps.abstracts.middleware import UserLanguageMiddleware
from apps.users.models import User


class LanguageTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = User.objects.create_user(email="language@kbtu.kz", preferred_language="ru")
        self.factory = RequestFactory()
        self.middleware = UserLanguageMiddleware(
            lambda request: HttpResponse(translation.get_language())
        )

    def test_precedence_and_cache(self) -> None:
        token = str(AccessToken.for_user(self.user))
        request = self.factory.get(
            "/", HTTP_AUTHORIZATION="Bearer " + token, HTTP_ACCEPT_LANGUAGE="kk"
        )
        request.session = {}
        self.assertEqual(self.middleware(request).content, b"ru")
        with self.assertNumQueries(0):
            self.assertEqual(self.middleware(request)["Content-Language"], "ru")
        request = self.factory.get("/?lang=kz", HTTP_AUTHORIZATION="Bearer " + token)
        request.session = {}
        self.assertEqual(self.middleware(request).content, b"kk")

    def test_invalid_token_header_and_fallback(self) -> None:
        for header, expected in [("ru", "ru"), ("kz", "kk"), ("xx", "en")]:
            request = self.factory.get(
                "/", HTTP_AUTHORIZATION="Bearer invalid", HTTP_ACCEPT_LANGUAGE=header
            )
            request.session = {}
            self.assertEqual(self.middleware(request)["Content-Language"], expected)
