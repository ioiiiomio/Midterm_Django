from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.users.cache import clear_preferred_language
from apps.users.models import Notification, User
from apps.users.pubsub import publish_notification


@receiver(post_save, sender=User)
def clear_language_cache(
    sender: type[User], instance: User, update_fields: frozenset | None, **kwargs: object
) -> None:
    if update_fields is None or "preferred_language" in update_fields:
        transaction.on_commit(lambda: clear_preferred_language(instance.pk), robust=True)


@receiver(post_save, sender=Notification)
def publish_new_notification(
    sender: type[Notification], instance: Notification, created: bool, **kwargs: object
) -> None:
    """A signal, not a call inside notify(): clubs, library and tutoring
    create rows directly.

    on_commit: if the email fails, notify() rolls the row back, and nobody should
    have heard about it.
    """
    if created:
        transaction.on_commit(lambda: publish_notification(instance), robust=True)
