"""Cache invalidation for the tutoring Redis keys (task 5.4).

Invalidation runs in transaction.on_commit, so a request that reads between the write and the
commit cannot put the old data back into the cache after it was cleared.
"""

from typing import Any

from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from apps.tutoring.cache import invalidate_rating, invalidate_tutors
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.users.models import User


# User fields shown in the directory or deciding whether the tutor is listed at all.
DIRECTORY_USER_FIELDS = {"first_name", "last_name", "is_active", "deleted_at"}
# A deactivated student's reviews disappear from every rating.
ACCOUNT_STATE_FIELDS = {"is_active", "deleted_at"}


@receiver(post_save, sender=TutorProfile)
@receiver(post_delete, sender=TutorProfile)
def directory_changed(sender: type, instance: Any, **kwargs: Any) -> None:
    """A profile (including is_available) changed: the directory is stale."""
    transaction.on_commit(invalidate_tutors)


@receiver(post_save, sender=Subject)
@receiver(post_delete, sender=Subject)
def subject_changed(sender: type, instance: Subject, **kwargs: Any) -> None:
    """Subject ids are in the directory, and a deleted subject hides its sessions' reviews."""
    transaction.on_commit(invalidate_tutors)
    transaction.on_commit(invalidate_rating)


@receiver(m2m_changed, sender=TutorProfile.subjects.through)
def tutor_subjects_changed(sender: type, instance: Any, action: str, **kwargs: Any) -> None:
    # The serializer saves the profile first and sets subjects afterwards, so post_save alone
    # would clear the cache before the subjects exist when there is no outer transaction.
    if action in {"post_add", "post_remove", "post_clear"}:
        transaction.on_commit(invalidate_tutors)


@receiver(post_save, sender=User)
def user_changed(sender: type, instance: User, **kwargs: Any) -> None:
    fields = kwargs.get("update_fields")
    # Logins only touch last_login; that must not empty the cache.
    if instance.role == User.Role.TUTOR:
        # The tutor's name is in the directory and a deactivated tutor leaves it.
        if fields is None or DIRECTORY_USER_FIELDS & set(fields):
            transaction.on_commit(invalidate_tutors)
    elif instance.role == User.Role.STUDENT and fields and ACCOUNT_STATE_FIELDS & set(fields):
        transaction.on_commit(invalidate_rating)


@receiver(post_save, sender=Review)
@receiver(post_delete, sender=Review)
def review_changed(sender: type, instance: Review, **kwargs: Any) -> None:
    """A review was created, edited, soft-deleted or removed: the tutor's rating is stale."""
    tutor_id = (
        Booking.objects.filter(pk=instance.booking_id)
        .values_list("session__tutor_id", flat=True)
        .first()
    )
    transaction.on_commit(lambda: invalidate_rating(tutor_id))


@receiver(post_save, sender=Booking)
def booking_changed(sender: type, instance: Booking, **kwargs: Any) -> None:
    """Soft-deleting or restoring a booking hides or shows its review in the rating."""
    tutor_id = (
        Review.objects.filter(booking_id=instance.pk)
        .values_list("booking__session__tutor_id", flat=True)
        .first()
    )
    if tutor_id is not None:
        transaction.on_commit(lambda: invalidate_rating(tutor_id))


@receiver(post_save, sender=TutoringSession)
def session_deleted(sender: type, instance: TutoringSession, **kwargs: Any) -> None:
    """The API hides the reviews of a deleted session, so the tutor's rating changes."""
    if instance.deleted_at is not None:
        transaction.on_commit(lambda: invalidate_rating(instance.tutor_id))
