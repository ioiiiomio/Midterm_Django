import logging
from collections.abc import Callable
from typing import TypeVar

from redis.exceptions import RedisError

from apps.abstracts.cache import get_or_set, invalidate_prefix


T = TypeVar("T")

logger = logging.getLogger(__name__)

CLUB_LIST_TTL = 300


def safe_cache_get_or_set(key: str, producer: Callable[[], T], timeout: int) -> T:
    try:
        return get_or_set(key, producer, timeout)
    except RedisError:
        logger.warning("Cache read skipped, Redis is unavailable: %s", key)
        return producer()

def invalidate_club_lists() -> None:
    try:
        invalidate_prefix("clubs:list")
    except RedisError:
        logger.warning("Cache prefix invalidate skipped, Redis is unavailable: clubs:list")
