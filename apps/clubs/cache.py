import logging
from collections.abc import Callable
from typing import Any

from redis.exceptions import RedisError

from apps.abstracts.cache import get_or_set, invalidate, invalidate_prefix, make_key
from apps.clubs.models import Membership


logger = logging.getLogger(__name__)

CLUB_LIST_TTL = 300
MEMBERS_COUNT_TTL = 300


def safe_cache_get_or_set(key: str, producer: Callable[[], Any], timeout: int) -> Any:
    try:
        return get_or_set(key, producer, timeout)
    except RedisError:
        logger.warning("Cache read/write skipped, Redis is unavailable: %s", key)
        return producer()


def get_cached_members_count(club_id: int) -> int:
    key = make_key("clubs", "members_count", club_id)
    return int(
        safe_cache_get_or_set(
            key,
            lambda: (
                Membership.objects.active()
                .filter(club_id=club_id, status=Membership.Status.APPROVED)
                .count()
            ),
            MEMBERS_COUNT_TTL,
        )
    )


def invalidate_members_count(club_id: int) -> None:
    try:
        invalidate(make_key("clubs", "members_count", club_id))
    except RedisError:
        logger.warning(
            "Cache invalidate skipped, Redis is unavailable: clubs:members_count:%s",
            club_id,
        )


def invalidate_club_lists() -> None:
    try:
        invalidate_prefix("clubs:list")
    except RedisError:
        logger.warning("Cache prefix invalidate skipped, Redis is unavailable: clubs:list")
