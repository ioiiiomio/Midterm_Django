"""Redis keys of the tutoring app (task 5.4).

Django adds the "campus:1:" prefix itself, so the stored keys look like
"campus:1:tutoring:tutors:...". Every key and its TTL is listed here and in the README.

- tutoring:tutors:<url>:<subject,q,page>, TTL 5 min. One entry per directory page and filter set:
  the directory is the most read page and changes rarely.
- tutoring:rating:<tutor_id>, TTL 5 min. The average rating and review count of one tutor: one
  aggregate over all of the tutor's reviews instead of a query on every stats request.

Explicit invalidation (signals.py) keeps both keys correct at once; the TTL is only the safety
net for changes that have no signal (for example an admin form that saves a student account
without update_fields).

Redis is a cache here, not a dependency: when it is down the endpoints compute the answer from
the database, the same way the shared @rate_limit skips its check.
"""

import logging
from collections.abc import Callable
from typing import Any

from redis.exceptions import RedisError
from rest_framework.request import Request

from apps.abstracts.cache import get_or_set, invalidate, invalidate_prefix, make_key, params_part


logger = logging.getLogger(__name__)

# The directory changes only when a tutor edits a profile; 5 min of staleness is harmless and
# every change clears it anyway.
TUTORS_TTL = 5 * 60
# One aggregate per tutor, cleared on every review change. 5 min bounds the staleness of the
# changes that cannot be observed (see the module docstring).
RATING_TTL = 5 * 60

TUTORS_PREFIX = "tutoring:tutors:"
RATING_PREFIX = "tutoring:rating:"

# Only these query parameters change the directory response. Any other parameter is ignored by
# the view, so it must not create a key of its own (otherwise "?x=<random>" fills Redis).
DIRECTORY_PARAMS = ("subject", "q", "page")


def tutors_key(request: Request) -> str:
    # The paginated body contains absolute next/previous links, so the URL is part of the key.
    query = request.query_params
    params = {name: query[name] for name in DIRECTORY_PARAMS if name in query}
    url = request.build_absolute_uri(request.path)
    return make_key("tutoring", "tutors", url, params_part(params))


def rating_key(tutor_id: int) -> str:
    return make_key("tutoring", "rating", tutor_id)


def cached(key: str, producer: Callable[[], Any], ttl: int) -> Any:
    """get_or_set that falls back to the database when Redis is unavailable."""
    try:
        return get_or_set(key, producer, ttl)
    except RedisError:
        logger.warning("Cache skipped, Redis is unavailable: %s", key)
        return producer()


def invalidate_tutors() -> None:
    """Clear every cached directory page."""
    try:
        invalidate_prefix(TUTORS_PREFIX)
    except RedisError:
        logger.warning("Cache not cleared, Redis is unavailable: %s*", TUTORS_PREFIX)


def invalidate_rating(tutor_id: int | None = None) -> None:
    """Clear one tutor's rating, or all ratings when the tutor is unknown."""
    try:
        if tutor_id is None:
            invalidate_prefix(RATING_PREFIX)
        else:
            invalidate(rating_key(tutor_id))
    except RedisError:
        logger.warning("Cache not cleared, Redis is unavailable: %s%s", RATING_PREFIX, tutor_id)


def invalidate_all() -> None:
    """Clear every tutoring key (used by tests to start from an empty cache)."""
    invalidate_tutors()
    invalidate_rating()
