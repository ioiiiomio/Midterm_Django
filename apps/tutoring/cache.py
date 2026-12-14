import logging
from collections.abc import Callable, Mapping
from typing import TypeVar

from django.core.cache import cache
from redis.exceptions import RedisError

from apps.abstracts.cache import invalidate_prefix, make_key, params_part


logger = logging.getLogger(__name__)
T = TypeVar("T")

TUTOR_DIRECTORY_TTL = 5 * 60
TUTOR_RATING_TTL = 5 * 60


def directory_key(url: str, params: Mapping[str, str]) -> str:
    """tutoring:tutors:<url>:<all query params>; next / previous links are absolute."""
    return make_key("tutoring", "tutors", url, params_part(params))


def rating_key(tutor_id: int) -> str:
    return make_key("tutoring", "rating", tutor_id)


def cached_value(key: str, producer: Callable[[], T], timeout: int) -> T:
    try:
        return cache.get_or_set(key, producer, timeout)
    except RedisError:
        logger.warning("Tutoring cache read failed; computing uncached value for %s", key)
        return producer()


def invalidate_directory() -> None:
    try:
        invalidate_prefix(make_key("tutoring", "tutors"))
    except RedisError:
        logger.warning("Tutoring tutor-directory cache invalidation failed")


def invalidate_rating(tutor_id: int) -> None:
    try:
        cache.delete(rating_key(tutor_id))
    except RedisError:
        logger.warning("Tutoring rating cache invalidation failed for tutor %s", tutor_id)
