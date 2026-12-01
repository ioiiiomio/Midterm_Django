from typing import Callable

from django.http import HttpRequest, HttpResponse
from django.utils import translation
from django.utils.translation.trans_real import parse_accept_lang_header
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
                    user_id = int(AccessToken(header[1])["user_id"])
                except (TokenError, ValueError, TypeError, KeyError):
                    pass
            elif request.session.get("_auth_user_id"):
                user_id = request.session["_auth_user_id"]
            if user_id:
                language = normalize_language(get_preferred_language(user_id))
        if language is None:
            accepted = request.headers.get("Accept-Language", "")
            language = next(
                (
                    candidate
                    for code, quality in parse_accept_lang_header(accepted)
                    if quality > 0 and (candidate := normalize_language(code.split("-")[0]))
                ),
                "en",
            )
        with translation.override(language):
            request.LANGUAGE_CODE = language
            response = self.get_response(request)
            response.setdefault("Content-Language", language)
            return response
