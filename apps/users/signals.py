from typing import Any

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.users.cache import clear_preferred_language
from apps.users.models import User


@receiver(post_save, sender=User)
def clear_language_cache(
    sender: type[User], instance: User, update_fields: frozenset | None, **kwargs: Any
) -> None:
    if update_fields is None or "preferred_language" in update_fields:
        transaction.on_commit(lambda: clear_preferred_language(instance.pk), robust=True)
