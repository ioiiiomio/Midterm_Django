from datetime import timedelta
from smtplib import SMTPException

from celery import shared_task
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone, translation
from django.utils.translation import gettext

from apps.tutoring.models import Booking, TutoringSession
from apps.users.models import Notification, User


EMAIL_TASK_OPTIONS = {
    "autoretry_for": (SMTPException, ConnectionError),
    "retry_backoff": True,
    "max_retries": 3,
}


def _send_tutoring_message(
    user: User,
    *,
    subject_message: str,
    body_message: str,
    template_name: str,
    context: dict[str, str],
) -> None:
    with translation.override(user.preferred_language):
        subject = gettext(subject_message)
        body = gettext(body_message) % {"name": user.first_name, **context}
        rendered_body = render_to_string(
            f"tutoring/emails/{template_name}.txt",
            {"body": body},
        )
        send_mail(subject, rendered_body, None, [user.email])
        Notification.objects.create(
            user=user,
            kind=Notification.Kind.TUTORING,
            title=subject,
            body=body,
        )


def _session_context(session: TutoringSession) -> dict[str, str]:
    return {
        "title": session.title,
        "starts_at": timezone.localtime(session.starts_at).strftime("%Y-%m-%d %H:%M"),
    }


@shared_task(**EMAIL_TASK_OPTIONS)
def send_booking_confirmation(booking_id: int) -> None:
    booking = (
        Booking.objects.active()
        .filter(pk=booking_id, status=Booking.Status.CONFIRMED)
        .select_related("student", "session__tutor__user")
        .first()
    )
    if booking is None:
        return

    context = _session_context(booking.session)
    for user in (booking.student, booking.session.tutor.user):
        _send_tutoring_message(
            user,
            subject_message="Tutoring booking confirmed",
            body_message=(
                "Hello, %(name)s!\n\n"
                "Your tutoring session \"%(title)s\" is confirmed for %(starts_at)s."
            ),
            template_name="booking_confirmation",
            context=context,
        )


@shared_task(**EMAIL_TASK_OPTIONS)
def notify_students_session_cancelled(
    session_id: int,
    booking_ids: list[int] | None = None,
) -> None:
    bookings = Booking.objects.active().filter(
        session_id=session_id,
        status=Booking.Status.CANCELLED,
        student__in=User.objects.active().filter(is_active=True),
    )
    if booking_ids is not None:
        bookings = bookings.filter(pk__in=booking_ids)
    for booking in bookings.select_related("student", "session").distinct():
        _send_tutoring_message(
            booking.student,
            subject_message="Tutoring session cancelled",
            body_message=(
                "Hello, %(name)s!\n\n"
                "The tutoring session \"%(title)s\" scheduled for %(starts_at)s "
                "has been cancelled."
            ),
            template_name="session_cancelled",
            context=_session_context(booking.session),
        )


@shared_task(**EMAIL_TASK_OPTIONS)
def send_session_reminders() -> int:
    now = timezone.now()
    session_ids = TutoringSession.objects.active().filter(
        is_cancelled=False,
        starts_at__gt=now,
        starts_at__lte=now + timedelta(hours=1),
        reminder_sent_at__isnull=True,
        tutor__user__in=User.objects.active().filter(is_active=True),
        bookings__in=Booking.objects.active().filter(status=Booking.Status.CONFIRMED),
    ).values_list("pk", flat=True).distinct()

    sent = 0
    for session_id in session_ids.iterator():
        with transaction.atomic():
            session = (
                TutoringSession.objects.active()
                .select_for_update()
                .filter(
                    pk=session_id,
                    is_cancelled=False,
                    reminder_sent_at__isnull=True,
                    starts_at__gt=timezone.now(),
                    starts_at__lte=timezone.now() + timedelta(hours=1),
                )
                .select_related("tutor__user")
                .first()
            )
            if session is None:
                continue
            recipients = list(
                User.objects.active()
                .filter(
                    is_active=True,
                    pk__in=Booking.objects.active()
                    .filter(session=session, status=Booking.Status.CONFIRMED)
                    .values_list("student_id", flat=True),
                )
                .distinct()
            )
            session.reminder_sent_at = timezone.now()
            session.save(update_fields=("reminder_sent_at", "updated_at"))
            recipients.append(session.tutor.user)

        context = _session_context(session)
        for user in recipients:
            _send_tutoring_message(
                user,
                subject_message="Tutoring session reminder",
                body_message=(
                    "Hello, %(name)s!\n\n"
                    "Reminder: your tutoring session \"%(title)s\" starts at %(starts_at)s."
                ),
                template_name="session_reminder",
                context=context,
            )
            sent += 1
    return sent


@shared_task(**EMAIL_TASK_OPTIONS)
def request_reviews() -> int:
    booking_ids = Booking.objects.active().filter(
        status=Booking.Status.CONFIRMED,
        review_requested_at__isnull=True,
        session__is_cancelled=False,
        session__deleted_at__isnull=True,
        session__ends_at__lte=timezone.now(),
        review__isnull=True,
        student__in=User.objects.active().filter(is_active=True),
    ).values_list("pk", flat=True)

    sent = 0
    for booking_id in booking_ids.iterator():
        with transaction.atomic():
            booking = (
                Booking.objects.active()
                .select_for_update()
                .filter(
                    pk=booking_id,
                    status=Booking.Status.CONFIRMED,
                    review_requested_at__isnull=True,
                    session__is_cancelled=False,
                    session__deleted_at__isnull=True,
                    session__ends_at__lte=timezone.now(),
                    review__isnull=True,
                    student__in=User.objects.active().filter(is_active=True),
                )
                .select_for_update(of=("self",))
                .select_related("student", "session")
                .first()
            )
            if booking is None:
                continue
            booking.review_requested_at = timezone.now()
            booking.save(update_fields=("review_requested_at", "updated_at"))

        _send_tutoring_message(
            booking.student,
            subject_message="Share your tutoring review",
            body_message=(
                "Hello, %(name)s!\n\n"
                "Your tutoring session \"%(title)s\" has ended. Please leave a review."
            ),
            template_name="review_request",
            context=_session_context(booking.session),
        )
        sent += 1
    return sent
