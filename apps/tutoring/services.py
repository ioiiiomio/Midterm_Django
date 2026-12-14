from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ValidationError

from apps.abstracts.models import AbstractBaseModel
from apps.tutoring.models import Booking, Subject, TutoringSession, TutorProfile
from apps.users.models import User


def clean_and_save(instance: AbstractBaseModel) -> None:
    """DRF does not run Model.full_clean(); preserve the midterm business rules."""
    try:
        instance.full_clean()
    except ModelValidationError as error:
        raise ValidationError(
            error.message_dict if hasattr(error, "message_dict") else error.messages
        ) from error
    instance.save()


def visible_sessions() -> QuerySet:
    return TutoringSession.objects.active().filter(
        tutor__in=TutorProfile.objects.active().filter(
            user__in=User.objects.active().filter(is_active=True),
        ),
        subject__in=Subject.objects.active(),
    )


def with_seats(queryset: QuerySet, viewer: User | AnonymousUser | None = None) -> QuerySet:
    """Add booked_count, spots_left and viewer_has_booking to a session queryset.

    One COUNT and one EXISTS in the same query, so a page of sessions never runs a
    query per row. viewer_has_booking decides who may see meeting_url.
    """
    confirmed = Q(
        bookings__deleted_at__isnull=True,
        bookings__status=Booking.Status.CONFIRMED,
    )
    queryset = queryset.annotate(booked_count=Count("bookings", filter=confirmed)).annotate(
        spots_left=F("capacity") - F("booked_count")
    )
    viewer_id = getattr(viewer, "pk", None)
    has_booking = Booking.objects.active().filter(
        session_id=OuterRef("pk"),
        student_id=viewer_id,
        status=Booking.Status.CONFIRMED,
    )
    return queryset.annotate(viewer_has_booking=Exists(has_booking))


@transaction.atomic
def book_session(student: User, session_id: int) -> Booking:
    # Serialize this student's bookings too, including requests for different tutors.
    User.objects.select_for_update().get(pk=student.pk)
    session = get_object_or_404(
        visible_sessions().select_for_update(of=("self",)).select_related("tutor__user"),
        pk=session_id,
    )
    booking = Booking.objects.filter(student=student, session=session).first()
    if booking and booking.deleted_at is None and booking.status == Booking.Status.CONFIRMED:
        raise ValidationError({"session": _("You already have a booking for this session.")})
    if booking is None:
        booking = Booking(student=student, session=session)
    booking.status = Booking.Status.CONFIRMED
    booking.deleted_at = None
    clean_and_save(booking)
    from apps.tutoring.tasks import send_booking_confirmation

    transaction.on_commit(lambda: send_booking_confirmation.delay(booking.pk))
    return booking


@transaction.atomic
def cancel_session(session_id: int, *, delete: bool = False) -> TutoringSession:
    session = TutoringSession.objects.select_for_update().get(pk=session_id)
    booking_ids = list(
        session.bookings.active()
        .filter(status=Booking.Status.CONFIRMED)
        .values_list("pk", flat=True)
    )
    if session.starts_at <= timezone.now():
        if delete:
            session.soft_delete()
            return session
        raise ValidationError(_("Sessions that have already started cannot be cancelled."))
    was_cancelled = session.is_cancelled
    session.is_cancelled = True
    clean_and_save(session)
    session.bookings.active().filter(status=Booking.Status.CONFIRMED).update(
        status=Booking.Status.CANCELLED,
        updated_at=timezone.now(),
    )
    if booking_ids and not was_cancelled:
        from apps.tutoring.tasks import notify_students_session_cancelled

        transaction.on_commit(
            lambda: notify_students_session_cancelled.delay(session.pk, booking_ids)
        )
    if delete:
        session.soft_delete()
    return session


@transaction.atomic
def cancel_booking(booking_id: int) -> Booking:
    original = Booking.objects.get(pk=booking_id)
    # Same lock ordering as book_session: student, session, booking.
    User.objects.select_for_update().get(pk=original.student_id)
    TutoringSession.objects.select_for_update().get(pk=original.session_id)
    booking = Booking.objects.select_for_update().select_related("session").get(pk=booking_id)
    if booking.session.starts_at <= timezone.now():
        raise ValidationError(_("A booking cannot be cancelled after the session starts."))
    booking.status = Booking.Status.CANCELLED
    clean_and_save(booking)
    return booking
