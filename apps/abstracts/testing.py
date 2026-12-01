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
