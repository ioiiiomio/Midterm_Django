"""Live notifications through Redis pub/sub (E3-11).

Every new Notification row is also published to the channel notifications:<user_id>
(the post_save signal in signals.py). Pub/sub stores nothing: a message reaches whoever
is subscribed at that moment and is gone. The row in the database stays the source of
truth, the channel only saves a client from polling unread-count.

    python manage.py listen_notifications --user demo.student@example.com
"""

import json
import logging

from django_redis import get_redis_connection
from redis.client import PubSub
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from apps.users.models import Notification


logger = logging.getLogger(__name__)

SUBSCRIBE_TIMEOUT = 5  # seconds


def channel_name(user_id: int) -> str:
    return f"notifications:{user_id}"


def publish_notification(notification: Notification) -> None:
    """Never raises: the row is saved already, so a Redis problem must not fail the
    Celery task. A retry would send the same email again."""
    message = {
        "id": notification.pk,
        "kind": notification.kind,
        "title": notification.title,
    }
    try:
        get_redis_connection("default").publish(
            channel_name(notification.user_id), json.dumps(message, ensure_ascii=False)
        )
    except RedisError:
        logger.warning("Notification %s was saved but not published", notification.pk)


def subscribe(user_id: int) -> PubSub:
    """Returns once Redis has confirmed the subscription: anything published before
    that is lost. Close it when done (`with subscribe(user_id) as pubsub:`)."""
    pubsub = get_redis_connection("default").pubsub()
    pubsub.subscribe(channel_name(user_id))
    if pubsub.get_message(timeout=SUBSCRIBE_TIMEOUT) is None:
        pubsub.close()
        raise RedisTimeoutError("Redis did not confirm the subscription")
    # from here on only notifications, also after a reconnect
    pubsub.ignore_subscribe_messages = True
    return pubsub
