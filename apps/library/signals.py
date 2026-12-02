"""keep the library cache in sync with the database."""

from typing import Any

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.library.cache import clear_subjects
from apps.tutoring.models import Subject


@receiver(post_save, sender=Subject)
@receiver(post_delete, sender=Subject)
def clear_subject_cache(sender: type[Subject], instance: Subject, **kwargs: Any) -> None:
    """Any subject change (create, edit, soft delete, delete) clears the cached list.

    on_commit: clear only after the change is really saved, so a request in
    between can't put the old list bach into the cache.
    """
    transaction.on_commit(clear_subjects, robust=True)
