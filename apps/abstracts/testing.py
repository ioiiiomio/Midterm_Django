import time
from unittest import mock

from django.core.cache import cache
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
