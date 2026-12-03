from datetime import timedelta
from smtplib import SMTPException

from celery import shared_task
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone, translation
from django.utils.translation import gettext

from apps.clubs.models import Club, ClubAnnouncement, Membership
from apps.users.models import Notification, User


STALE_REQUEST_DAYS = 14

EMAIL_TASK_OPTIONS = {
    "autoretry_for": (SMTPException, ConnectionError),
    "retry_backoff": True,
    "max_retries": 3,
}


def _send_club_notification(user: User, title: str, body: str) -> None:
    """In-app notification now, email in its own task.

    The email is a separate task so an SMTP retry resends only that one email.
    If the whole broadcast task retried instead, every member it had already
    handled would get a second notification and a second email.
    """
    Notification.objects.create(
        user=user,
        kind=Notification.Kind.CLUBS,
        title=title,
        body=body,
    )
    send_club_email.delay(user.email, title, body)


@shared_task(**EMAIL_TASK_OPTIONS)
def send_club_email(email: str, title: str, body: str) -> None:
    send_mail(title, body, None, [email])


@shared_task
def notify_president_new_request(membership_id: int) -> None:
    membership = (
        Membership.objects.active()
        .select_related("club", "club__president", "user")
        .filter(pk=membership_id, status=Membership.Status.PENDING)
        .first()
    )
    if membership is None or membership.club.deleted_at is not None:
        return

    president = membership.club.president
    if not president.is_active or president.deleted_at is not None:
        return

    applicant_name = membership.user.full_name.strip() or membership.user.email
    with translation.override(president.preferred_language):
        title = gettext("New membership request for %(club)s") % {"club": membership.club.name}
        body = gettext(
            "Hello, %(president)s!\n\n"
            "%(applicant)s (%(email)s) requested to join %(club)s.\n"
            "Review pending requests in KBTU CampusHub."
        ) % {
            "president": president.first_name,
            "applicant": applicant_name,
            "email": membership.user.email,
            "club": membership.club.name,
        }
        _send_club_notification(president, title, body)


@shared_task
def notify_applicant_decision(membership_id: int) -> None:
    membership = (
        Membership.objects.active()
        .select_related("club", "user")
        .filter(
            pk=membership_id,
            status__in=(Membership.Status.APPROVED, Membership.Status.REJECTED),
        )
        .first()
    )
    if membership is None or membership.club.deleted_at is not None:
        return

    applicant = membership.user
    if not applicant.is_active or applicant.deleted_at is not None:
        return

    with translation.override(applicant.preferred_language):
        if membership.status == Membership.Status.APPROVED:
            title = gettext("Your request to join %(club)s was approved") % {
                "club": membership.club.name
            }
            body = gettext(
                "Hello, %(name)s!\n\n"
                "Welcome to %(club)s! Your membership request has been approved."
            ) % {"name": applicant.first_name, "club": membership.club.name}
        else:
            title = gettext("Your request to join %(club)s was rejected") % {
                "club": membership.club.name
            }
            body = gettext(
                "Hello, %(name)s!\n\n"
                "Your request to join %(club)s was rejected. You may apply again after 7 days."
            ) % {"name": applicant.first_name, "club": membership.club.name}
        _send_club_notification(applicant, title, body)


@shared_task
def broadcast_announcement(announcement_id: int) -> None:
    announcement = (
        ClubAnnouncement.objects.active()
        .select_related("club", "author")
        .filter(pk=announcement_id)
        .first()
    )
    if announcement is None or announcement.club.deleted_at is not None:
        return

    memberships = (
        Membership.objects.active()
        .select_related("user")
        .filter(
            club=announcement.club,
            status=Membership.Status.APPROVED,
            user__is_active=True,
            user__deleted_at__isnull=True,
        )
    )
    for membership in memberships:
        recipient = membership.user
        with translation.override(recipient.preferred_language):
            title = gettext("[%(club)s] %(title)s") % {
                "club": announcement.club.name,
                "title": announcement.title,
            }
            body = gettext("Hello, %(name)s!\n\nNew announcement in %(club)s:\n\n%(body)s") % {
                "name": recipient.first_name,
                "club": announcement.club.name,
                "body": announcement.body,
            }
            _send_club_notification(recipient, title, body)


@shared_task
def expire_stale_join_requests() -> int:
    """Expire pending join requests older than 14 days and notify applicants."""
    cutoff = timezone.now() - timedelta(days=STALE_REQUEST_DAYS)
    stale_memberships = list(
        Membership.objects.active()
        .select_related("club", "user")
        .filter(
            status=Membership.Status.PENDING,
            club__in=Club.objects.active(),
            updated_at__lt=cutoff,
        )
    )

    expired_count = 0
    for membership in stale_memberships:
        with transaction.atomic():
            locked = (
                Membership.objects.active()
                .select_for_update()
                .filter(pk=membership.pk, status=Membership.Status.PENDING)
                .first()
            )
            if locked is None:
                continue
            locked.status = Membership.Status.EXPIRED
            locked.save(update_fields=["status", "updated_at"])
            expired_count += 1

        applicant = membership.user
        if applicant.is_active and applicant.deleted_at is None:
            with translation.override(applicant.preferred_language):
                title = gettext("Your request to join %(club)s expired") % {
                    "club": membership.club.name
                }
                body = gettext(
                    "Hello, %(name)s!\n\n"
                    "Your membership request to %(club)s expired after 14 days without a response. "
                    "You can submit a new request anytime."
                ) % {"name": applicant.first_name, "club": membership.club.name}
                _send_club_notification(applicant, title, body)

    return expired_count
