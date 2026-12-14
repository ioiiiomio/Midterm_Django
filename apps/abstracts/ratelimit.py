import functools
import ipaddress
import logging
import math
import time
from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest
from django.utils.translation import ngettext
from django_redis import get_redis_connection
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.exceptions import APIException, NotAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView


logger = logging.getLogger(__name__)

SCOPE_USER = "user"
SCOPE_IP = "ip"
SCOPE_USER_OR_IP = "user_or_ip"
SCOPES = (SCOPE_USER, SCOPE_IP, SCOPE_USER_OR_IP)

PERIODS = {"s": 1, "m": 60, "h": 60 * 60}

KEY_PREFIX = "rl"


class RateLimitExceeded(APIException):

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_code = "rate_limited"

    def __init__(self, wait: int) -> None:
        self.wait = wait
        detail = ngettext(
            "Too many requests. Try again in %(seconds)d second.",
            "Too many requests. Try again in %(seconds)d seconds.",
            wait,
        ) % {"seconds": wait}
        super().__init__(detail=detail)


def parse_rate(rate: str) -> tuple[int, int]:

    try:
        count, period = rate.split("/")
        limit = int(count)
        window = PERIODS[period.strip().lower()]
    except (ValueError, KeyError) as error:
        raise ValueError(f"Bad rate {rate!r}, expected like '5/m' or '20/s'.") from error
    if limit < 1:
        raise ValueError(f"Bad rate {rate!r}, the limit must be at least 1.")
    return limit, window


def _in_trusted_proxies(ip: str) -> bool:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for proxy in getattr(settings, "TRUSTED_PROXIES", ()):
        try:
            if address in ipaddress.ip_network(proxy.strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


def get_client_ip(request: HttpRequest) -> str:

    remote_addr = request.META.get("REMOTE_ADDR", "")
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if not forwarded or not _in_trusted_proxies(remote_addr):
        return remote_addr
    for ip in reversed([part.strip() for part in forwarded.split(",") if part.strip()]):
        if not _in_trusted_proxies(ip):
            return ip
    return remote_addr


def get_identity(request: Request, scope: str) -> str:

    user = getattr(request, "user", None)
    is_authenticated = bool(user and user.is_authenticated)
    if scope == SCOPE_USER:
        if not is_authenticated:
            raise NotAuthenticated()
        return f"user-{user.pk}"
    if scope == SCOPE_USER_OR_IP and is_authenticated:
        return f"user-{user.pk}"
    return f"ip-{get_client_ip(request)}"


def _now() -> float:

    return time.time()


def hit(key: str, window: int) -> int:

    connection = get_redis_connection("default")
    count = connection.incr(key)
    if count == 1:
        connection.expire(key, window)
    return count


def rate_limit(scope: str, rate: str, *, bucket: str | None = None) -> Callable:

    if scope not in SCOPES:
        raise ValueError(f"Bad scope {scope!r}, expected one of {SCOPES}.")
    limit, window = parse_rate(rate)

    def decorator(view_method: Callable) -> Callable:
        @functools.wraps(view_method)
        def wrapper(view: APIView, request: Request, *args: Any, **kwargs: Any) -> Response:
            identity = get_identity(request, scope)
            action = bucket or (
                f"{type(view).__name__}.{getattr(view, 'action', None) or view_method.__name__}"
            )
            now = _now()
            window_start = int(now // window) * window
            raw_key = (
                f"{KEY_PREFIX}:{scope}:{identity}:{action}:{window}s:{window_start}"
            )
            try:
                count = hit(cache.make_key(raw_key), window)
            except RedisError:

                logger.warning("Rate limit skipped, Redis is unavailable: %s", raw_key)
                return view_method(view, request, *args, **kwargs)

            if count > limit:
                retry_after = max(1, math.ceil(window_start + window - now))
                raise RateLimitExceeded(wait=retry_after)
            return view_method(view, request, *args, **kwargs)

        return wrapper

    return decorator
