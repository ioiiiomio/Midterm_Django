import time
from collections.abc import Callable
from typing import Any
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from redis.exceptions import RedisError

from apps.abstracts.cache import invalidate_prefix
from apps.abstracts.ratelimit import KEY_PREFIX


def redis_available() -> bool:
    try:
        cache.get("ping")
    except RedisError:
        return False
    return True


def clear_rate_limits() -> None:

    try:
        invalidate_prefix(f"{KEY_PREFIX}:")
    except RedisError:
        pass


class ClearRateLimitsMixin:

    def setUp(self) -> None:
        clear_rate_limits()
        super().setUp()


class RedisTestMixin(ClearRateLimitsMixin):

    def setUp(self) -> None:
        if not redis_available():
            self.skipTest("Redis is not running: docker compose up -d redis")
        super().setUp()


class FrozenRateLimitClockMixin:
    """Rate limits use fixed windows: N calls that straddle a minute boundary land in
    two windows and the test flakes. Freeze the limiter's clock mid-minute."""

    def setUp(self) -> None:
        super().setUp()
        frozen = (int(time.time()) // 3600) * 3600 + 30  # hh:00:30, far from a boundary
        patcher = mock.patch("apps.abstracts.ratelimit._now", return_value=frozen)
        patcher.start()
        self.addCleanup(patcher.stop)


def clear_cache() -> None:
    """Drop every key of this project in Redis (lists, counters, languages, limits)."""
    try:
        invalidate_prefix("")
    except RedisError:
        pass


class QueryBudgetMixin:
    """Prove that an endpoint makes the same number of queries for 1 row and for 21.

        class EventQueryTests(QueryBudgetMixin, TestCase):
            def test_list(self) -> None:
                self.client.credentials(HTTP_AUTHORIZATION=bearer(self.user))
                self.assert_constant_queries("/api/v1/events/events/", self.make_event)

    `make_row(number)` creates one row the endpoint will show. The cache is cleared
    before each counted call, so a cached list can't hide an N+1.
    """

    def count_queries(self, url: str, **extra: Any) -> int:
        clear_cache()
        with CaptureQueriesContext(connection) as context:
            response = self.client.get(url, **extra)
        self.assertEqual(response.status_code, 200, getattr(response, "data", response))
        self._last_queries = [query["sql"] for query in context.captured_queries]
        return len(context.captured_queries)

    def assert_constant_queries(
        self,
        url: str,
        make_row: Callable[[int], object],
        extra_rows: int = 20,
        **extra: Any,
    ) -> None:
        make_row(0)
        with_one = self.count_queries(url, **extra)
        for number in range(1, extra_rows + 1):
            make_row(number)
        with_many = self.count_queries(url, **extra)
        self.assertEqual(
            with_many,
            with_one,
            f"{url}: {with_one} queries for 1 row, {with_many} for {extra_rows + 1} rows "
            f"(N+1). Queries with many rows:\n" + "\n".join(self._last_queries),
        )
