from celery import shared_task
from django.core.cache import cache
from django.utils import timezone

from apps.abstracts.cache import make_key


PING_KEY = make_key("abstracts", "ping", "last")
# 3 missed runs (every 10 min) -> the key is gone -> beat or the worker is down
PING_TTL = 30 * 60


@shared_task(name="abstracts.ping")
def ping() -> str:
    """Heartbeat (task 0.7): proves that beat schedules and the worker runs tasks.

    Check it: `docker compose exec web python manage.py shell -c
    "from django.core.cache import cache; print(cache.get('abstracts:ping:last'))"`
    """
    now = timezone.now().isoformat()
    cache.set(PING_KEY, now, PING_TTL)
    return now
