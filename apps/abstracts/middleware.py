from typing import Callable

from django.http import HttpRequest, HttpResponse
from django.utils import translation
from django.utils.translation import get_language_from_request
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from apps.users.cache import get_preferred_language


def normalize_language(value: str | None) -> str | None:
    value = (value or "").lower()
    value = "kk" if value == "kz" else value
    return value if value in {"en", "ru", "kk"} else None


class UserLanguageMiddleware:
    def __init__(self, get_response: Callable) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        language = normalize_language(request.GET.get("lang"))
        if language is None:
            header = request.headers.get("Authorization", "").split()
            user_id = None
            if len(header) == 2 and header[0].lower() == "bearer":
                try:
                    user_id = AccessToken(header[1]).get("user_id")
                except (TokenError, ValueError, TypeError):
                    pass
            elif request.session.get("_auth_user_id"):
                user_id = request.session["_auth_user_id"]
            if user_id:
                language = normalize_language(get_preferred_language(user_id))
        if language is None:
            # Django does not recognize the historical kz alias.
            original = request.META.get("HTTP_ACCEPT_LANGUAGE")
            if original:
                request.META["HTTP_ACCEPT_LANGUAGE"] = original.replace("kz", "kk")
            language = normalize_language(get_language_from_request(request)) or "en"
        with translation.override(language):
            request.LANGUAGE_CODE = language
            response = self.get_response(request)
            response["Content-Language"] = language
            return response
