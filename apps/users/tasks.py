from smtplib import SMTPException

from celery import shared_task
from django.core.mail import send_mail
from django.utils import translation
from django.utils.translation import gettext

from apps.users.cache import OTP_TTL, PASSWORD_RESET_TTL, issue_otp
from apps.users.models import User


EMAIL_TASK_OPTIONS = {
    "autoretry_for": (SMTPException, ConnectionError),
    "retry_backoff": True,  # 1 s, 2 s, 4 s
    "max_retries": 3,
}


@shared_task(**EMAIL_TASK_OPTIONS)
def send_otp_email(user_id: int) -> None:

    user = User.objects.active().filter(pk=user_id, is_email_verified=False).first()
    if user is None:
        return
    code = issue_otp(user.email)
    with translation.override(user.preferred_language):
        subject = gettext("Your KBTU CampusHub verification code")
        body = gettext(
            "Hello, %(name)s!\n\n"
            "Your verification code is %(code)s. It is valid for %(minutes)d minutes.\n\n"
            "If you did not sign up for KBTU CampusHub, ignore this email."
        ) % {"name": user.first_name, "code": code, "minutes": OTP_TTL // 60}
    send_mail(subject, body, None, [user.email])


@shared_task(**EMAIL_TASK_OPTIONS)
def send_password_reset_email(user_id: int, token: str) -> None:
    user = User.objects.active().filter(pk=user_id, is_active=True).first()
    if user is None:
        return
    with translation.override(user.preferred_language):
        subject = gettext("KBTU CampusHub password reset")
        body = gettext(
            "Hello, %(name)s!\n\n"
            "To set a new password, send this token to "
            "POST /api/v1/users/auth/password-reset-confirm/:\n\n"
            "%(token)s\n\n"
            "It works once and expires in %(minutes)d minutes. "
            "If you did not ask for a reset, ignore this email."
        ) % {"name": user.first_name, "token": token, "minutes": PASSWORD_RESET_TTL // 60}
    send_mail(subject, body, None, [user.email])


from .notification_tasks import deliver_notification, dispatch_pending  # noqa: E402, F401
