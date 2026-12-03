"""Users Celery tasks (task 1.6).

On demand (started with transaction.on_commit, they get ids, not objects):
    send_otp_email             register, resend_otp
    send_password_reset_email  password_reset_request
    send_welcome_notification  verify_otp succeeded

Periodic (CELERY_BEAT_SCHEDULE in settings/base.py):
    purge_unverified_users         daily 03:00
    purge_old_read_notifications   weekly, Sunday 04:00
"""

import logging
from datetime import timedelta
from smtplib import SMTPException

from celery import shared_task
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.users.cache import OTP_TTL, PASSWORD_RESET_TTL, issue_otp
from apps.users.models import Notification, User
from apps.users.notifications import email_user, notify


logger = logging.getLogger(__name__)

EMAIL_TASK_OPTIONS = {
    "autoretry_for": (SMTPException, ConnectionError),
    "retry_backoff": True,  # 1 s, 2 s, 4 s
    "max_retries": 3,
}

# An account nobody confirmed in 3 days is a typo or a bot
UNVERIFIED_MAX_AGE = timedelta(hours=72)
# Read notifications are history nobody opens; unread ones are always kept
READ_NOTIFICATION_MAX_AGE = timedelta(days=90)


@shared_task(**EMAIL_TASK_OPTIONS)
def send_otp_email(user_id: int) -> None:
    user = User.objects.active().filter(pk=user_id, is_email_verified=False).first()
    if user is None:
        return
    # a new code on every send: a retry after an SMTP error never mails an old code
    code = issue_otp(user.email)
    email_user(user, "users/otp", {"code": code, "minutes": OTP_TTL // 60})


@shared_task(**EMAIL_TASK_OPTIONS)
def send_password_reset_email(user_id: int, token: str) -> None:
    user = User.objects.active().filter(pk=user_id, is_active=True).first()
    if user is None:
        return
    email_user(
        user, "users/password_reset", {"token": token, "minutes": PASSWORD_RESET_TTL // 60}
    )


@shared_task(**EMAIL_TASK_OPTIONS)
def send_welcome_notification(user_id: int) -> None:
    """First in-app notification + email after the email is confirmed."""
    notify(user_id, "users/welcome")


@shared_task
def purge_unverified_users() -> int:
    """Delete accounts that never confirmed their email within 72 h.

    Why: bots can't park fake accounts, and someone who mistyped their email can
    register again with the right one (a soft delete would keep the email taken,
    so these rows are really deleted).

    Never touched: staff and superusers, and anyone who has ever logged in (for
    example users of the midterm template pages, which log in without an OTP).
    Safe to run twice: a second run finds nothing.
    """
    cutoff = timezone.now() - UNVERIFIED_MAX_AGE
    stale = User.objects.filter(
        is_email_verified=False,
        created_at__lt=cutoff,
        last_login__isnull=True,
        is_staff=False,
        is_superuser=False,
    )
    deleted = 0
    for user in stale.iterator():
        try:
            with transaction.atomic():
                user.delete()
        except ProtectedError:
            # e.g. an admin booked a tutoring session for this account
            logger.warning("Kept unverified user %s: other rows still point to it", user.pk)
            continue
        deleted += 1
    logger.info("purge_unverified_users deleted %d account(s)", deleted)
    return deleted


@shared_task
def purge_old_read_notifications() -> int:
    """Delete notifications read more than 90 days ago. Keeps the table (and the
    list endpoint) small; unread notifications are never deleted."""
    cutoff = timezone.now() - READ_NOTIFICATION_MAX_AGE
    deleted, _per_model = Notification.objects.filter(read_at__lt=cutoff).delete()
    return deleted
