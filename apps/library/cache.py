from collections.abc import Callable
from typing import Any

from django.core.cache import cache
from django.db.models import F

from apps.abstracts.cache import get_or_set, invalidate, make_key


SUBJECTS_TTL = 60 * 60
# rebuilt every night, the extra hour covers a late or slow task run
POPULAR_TTL = 25 * 60 * 60
POPULAR_SIZE = 10


# subject list
def subjects_key() -> str:
    return make_key("library", "subjects")


def get_subjects(producer: Callable[[], list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Subject list from Redis; on a miss producer() builds it and it is cached for 1 h."""
    return get_or_set(subjects_key(), producer, SUBJECTS_TTL)


def clear_subjects() -> None:
    invalidate(subjects_key())


# download counters
def downloads_key(resource_id: int) -> str:
    return make_key("library", "downloads", resource_id)


def count_download(resource_id: int) -> None:
    """+1 in Redis instead of an UPDATE in the database on every download."""
    key = downloads_key(resource_id)
    cache.add(key, 0, timeout=None)  # creates the counter only if it doesn't exist yet
    cache.incr(key)


def pending_downloads(resource_id: int) -> int:
    """Downloads counted in Redis that are not in the database yet."""
    return int(cache.get(downloads_key(resource_id)) or 0)


def flush_downloads() -> int:
    """Move every Redis counter into Resource.download_count. Returns how many resources changed.

    Subtracts exactly what was saved (decr), so downloads that happen
    while the flush runs are not lost.
    """
    from apps.library.models import Resource

    updated = 0
    for key in cache.keys(make_key("library", "downloads", "*")):
        count = int(cache.get(key) or 0)
        if count <= 0:
            continue
        resource_id = int(key.rsplit(":", 1)[-1])
        Resource.objects.filter(pk=resource_id).update(
            download_count=F("download_count") + count
        )
        cache.decr(key, count)
        updated += 1
    return updated


# popular resources
def popular_key(subject_id: int | None) -> str:
    return make_key("library", "popular", subject_id or "all")


def build_popular_ids(subject_id: int | None) -> list[int]:
    """Top 10 active resources by downloads, optionally of one subject."""
    from apps.library.models import Resource

    resources = Resource.objects.active()
    if subject_id:
        resources = resources.filter(subject_id=subject_id)
    return list(
        resources.order_by("-download_count", "-created_at").values_list(
            "pk", flat=True
        )[:POPULAR_SIZE]
    )


def get_popular_ids(subject_id: int | None) -> list[int]:
    """Popular resource ids from Redis; built from the database on a miss."""
    return get_or_set(
        popular_key(subject_id), lambda: build_popular_ids(subject_id), POPULAR_TTL
    )


def rebuild_popular(subject_ids: list[int]) -> None:
    """Recompute the "all" list and the list of every given subject."""
    for subject_id in [None, *subject_ids]:
        cache.set(popular_key(subject_id), build_popular_ids(subject_id), POPULAR_TTL)
