from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from apps.tutoring.cache import invalidate_directory, invalidate_rating
from apps.tutoring.models import Review, TutorProfile


@receiver(post_save, sender=TutorProfile)
@receiver(post_delete, sender=TutorProfile)
def clear_tutor_directory_cache(**kwargs: object) -> None:
    invalidate_directory()


@receiver(m2m_changed, sender=TutorProfile.subjects.through)
def clear_tutor_subject_cache(**kwargs: object) -> None:
    invalidate_directory()


def _review_tutor_id(review: Review) -> int | None:
    if review.booking_id:
        return review.booking.session.tutor_id
    return None


@receiver(post_save, sender=Review)
@receiver(post_delete, sender=Review)
def clear_tutor_rating_cache(instance: Review, **kwargs: object) -> None:
    tutor_id = _review_tutor_id(instance)
    if tutor_id is not None:
        invalidate_rating(tutor_id)
