"""Pick the language of every request (task 0.9).

Order, first match wins:
    1. ?lang=ru                      - handy for demos in Swagger
    2. the logged-in user's preferred_language (cached in Redis, 24 h)
    3. the Accept-Language header
    4. "en"

Why the middleware reads the JWT itself: DRF authenticates the Bearer token
inside the view, after all middleware has run, so request.user is still
anonymous here for API calls. We decode the access token (signature + expiry,
no DB query) only to get the user id, then read the language from Redis.
"""

from collections.abc import Callable

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.http import HttpRequest, HttpResponse
from django.utils import translation
from django.utils.cache import patch_vary_headers
from django.utils.translation.trans_real import parse_accept_lang_header
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import AccessToken


DEFAULT_LANGUAGE = "en"
# People write "kz" for Kazakh, Django's code is "kk"
LANGUAGE_ALIASES = {"kz": "kk"}

SOURCE_QUERY = "query"
SOURCE_USER = "user"
SOURCE_HEADER = "header"
SOURCE_DEFAULT = "default"


def supported_languages() -> set[str]:
    return {code for code, _name in settings.LANGUAGES}


def normalize_language(value: str | None) -> str | None:
    """'RU', 'ru-RU', 'kz' -> 'ru', 'ru', 'kk'. Anything we don't support -> None."""
    base = (value or "").strip().lower().replace("_", "-").split("-")[0]
    base = LANGUAGE_ALIASES.get(base, base)
    return base if base in supported_languages() else None


def user_id_from_bearer(request: HttpRequest) -> int | None:
    """User id from a valid, not expired access token. Bad tokens are ignored here:
    the view still answers 401 for them, we just don't use them for the language."""
    parts = request.headers.get("Authorization", "").split()
    if len(parts) != 2 or parts[0] not in jwt_settings.AUTH_HEADER_TYPES:
        return None
    try:
        return int(AccessToken(parts[1])[jwt_settings.USER_ID_CLAIM])
    except (TokenError, KeyError, TypeError, ValueError):
        return None


def user_id_from_session(request: HttpRequest) -> int | None:
    """Template pages and the admin log in with a session, not a JWT."""
    session = getattr(request, "session", None)
    if session is None:
        return None
    try:
        return int(session[SESSION_KEY])
    except (KeyError, TypeError, ValueError):
        return None


def language_from_header(request: HttpRequest) -> str | None:
    for code, quality in parse_accept_lang_header(request.headers.get("Accept-Language", "")):
        language = normalize_language(code)
        if quality > 0 and language:
            return language
    return None


def resolve_language(request: HttpRequest) -> tuple[str, str]:
    """Return (language, where it came from)."""
    from apps.users.cache import get_preferred_language

    language = normalize_language(request.GET.get("lang"))
    if language:
        return language, SOURCE_QUERY

    user_id = user_id_from_bearer(request) or user_id_from_session(request)
    if user_id:
        language = normalize_language(get_preferred_language(user_id))
        if language:
            return language, SOURCE_USER

    language = language_from_header(request)
    if language:
        return language, SOURCE_HEADER

    return DEFAULT_LANGUAGE, SOURCE_DEFAULT


class UserLanguageMiddleware:
    """Goes after SessionMiddleware (reads the session) and before CommonMiddleware."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        language, source = resolve_language(request)
        request.LANGUAGE_CODE = language
        request.language_source = source

        with translation.override(language):
            response = self.get_response(request)

        # a view may answer in another language on purpose (set_language does)
        response.setdefault("Content-Language", language)
        patch_vary_headers(response, ("Accept-Language", "Authorization"))
        return response
