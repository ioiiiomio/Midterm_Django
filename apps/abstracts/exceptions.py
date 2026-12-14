"""One error format for the whole API (task 0.3).

Every error answer looks like this:

    {"detail": "Only administrators can do this.", "code": "permission_denied"}

Validation errors (400) keep the per-field messages under "errors", so a client
can still show each message next to its form field:

    {
        "detail": "Some fields are not valid.",
        "code": "invalid",
        "errors": {"email": ["A user with this email already exists."]}
    }

The messages are lazy translations, so they come back in the language picked by
UserLanguageMiddleware (?lang=, the user's preferred_language, Accept-Language).
"""

from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from django.utils.translation import gettext, gettext_noop
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.serializers import as_serializer_error
from rest_framework.views import exception_handler as drf_exception_handler


VALIDATION_DETAIL = gettext_noop("Some fields are not valid.")

# DRF error details / codes: a message, or a dict / list nesting them
ErrorTree = str | dict[str, "ErrorTree"] | list["ErrorTree"] | tuple["ErrorTree", ...]


def _first_code(codes: ErrorTree) -> str | None:
    """get_codes() returns a str, a list or a dict of them - take the first one."""
    if isinstance(codes, str):
        return codes
    if isinstance(codes, dict):
        for value in codes.values():
            code = _first_code(value)
            if code:
                return code
    if isinstance(codes, list | tuple):
        for value in codes:
            code = _first_code(value)
            if code:
                return code
    return None


def _flatten(errors: ErrorTree) -> list[str]:
    if isinstance(errors, dict):
        return [message for value in errors.values() for message in _flatten(value)]
    if isinstance(errors, list | tuple):
        return [message for value in errors for message in _flatten(value)]
    return [errors]


def _validation_body(exc: exceptions.ValidationError) -> dict[str, Any]:
    detail = exc.detail
    # raise ValidationError("one message") -> ["one message"]
    if isinstance(detail, list) and len(detail) == 1 and not isinstance(detail[0], dict | list):
        return {"detail": detail[0], "code": _first_code(exc.get_codes()) or "invalid"}

    errors = detail if isinstance(detail, dict) else {"non_field_errors": detail}
    messages = _flatten(errors)
    return {
        # one problem -> show it directly; several -> a general sentence
        "detail": messages[0] if len(messages) == 1 else gettext(VALIDATION_DETAIL),
        "code": _first_code(exc.get_codes()) or "invalid",
        "errors": errors,
    }


def campus_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    # Model.full_clean() errors raised inside a view are a 400, not a 500
    if isinstance(exc, DjangoValidationError):
        exc = exceptions.ValidationError(as_serializer_error(exc))
    elif isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # a real bug: let Django show the 500

    if isinstance(exc, exceptions.ValidationError):
        response.data = _validation_body(exc)
        return response

    if isinstance(exc, exceptions.APIException):
        detail = exc.detail
        if isinstance(detail, dict) and "detail" in detail:
            # simplejwt's InvalidToken: {"detail": ..., "code": ..., "messages": [...]}
            body = {"detail": detail["detail"], "code": detail.get("code") or exc.default_code}
        else:
            body = {"detail": detail, "code": _first_code(exc.get_codes()) or exc.default_code}
        response.data = body
    return response
