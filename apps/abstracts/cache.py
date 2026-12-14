"""Redis cache helpers shared by all apps.

Key format: "<app>:<what>:<parts...>". Django adds the "campus:1:" prefix itself.
Write the TTL of every key you add next to it, so it can be explained at the defense.
"""

from collections.abc import Callable, Mapping
from typing import Any, TypeVar
from urllib.parse import urlencode

from django.core.cache import cache
from django.utils import translation


T = TypeVar("T")


def make_key(app: str, *parts: object) -> str:
    """make_key("events", "spots", 12) -> "events:spots:12"."""
    return ":".join([app, *(str(part) for part in parts)])


def make_localized_key(app: str, *parts: object) -> str:
    """Same as make_key, plus the active language.

    Use it for cached responses that contain translated text (choice labels,
    messages), otherwise a Russian user could get a cached English response.
    """
    return make_key(app, *parts, f"lang={translation.get_language() or 'en'}")


def params_part(params: Mapping[str, Any]) -> str:
    """Stable key part from query params: same filters in any order -> same key."""
    return urlencode(sorted((key, str(value)) for key, value in params.items()))


def get_or_set(key: str, producer: Callable[[], T], timeout: int) -> T:
    """Return the cached value, or compute it with producer() and cache it for timeout seconds."""
    return cache.get_or_set(key, producer, timeout)


# the name used in the endterm task list (0.5)
cache_get_or_set = get_or_set


def invalidate(key: str) -> None:
    cache.delete(key)


def invalidate_prefix(prefix: str) -> int:
    """Delete every key starting with prefix, e.g. invalidate_prefix("events:list")."""
    return cache.delete_pattern(f"{prefix}*")
