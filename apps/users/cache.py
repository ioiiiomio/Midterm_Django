import secrets
import time
from enum import Enum

from django.core.cache import cache

from apps.abstracts.cache import make_key


LANGUAGE_TTL = 24 * 60 * 60
OTP_TTL = 5 * 60
OTP_MAX_ATTEMPTS = 5
# between two "send me a code" emails
OTP_COOLDOWN = 60
PASSWORD_RESET_TTL = 15 * 60

# preferred language
def language_key(user_id: int) -> str:
    return make_key("users", "lang", user_id)


def language_from_db(user_id: int) -> str | None:
    from apps.users.models import User

    return (
        User.objects.active()
        .filter(pk=user_id, is_active=True)
        .values_list("preferred_language", flat=True)
        .first()
    )


def get_preferred_language(user_id: int) -> str | None:

    key = language_key(user_id)
    language = cache.get(key)
    if language is None:
        language = language_from_db(user_id)
        if language is not None:
            cache.set(key, language, LANGUAGE_TTL)
    return language


def clear_preferred_language(user_id: int) -> None:
    cache.delete(language_key(user_id))

# email verification codes
class OtpResult(Enum):
    OK = "ok"
    WRONG = "wrong"
    EXPIRED = "expired"
    # when too much requests
    LOCKED = "locked"

def _otp_keys(email: str) -> tuple[str, str]:
    email = email.lower()
    return make_key("users", "otp", email), make_key("users", "otp_attempts", email)


def issue_otp(email: str) -> str:

    code_key, attempts_key = _otp_keys(email)
    code = f"{secrets.randbelow(10**6):06d}"
    cache.set(code_key, code, OTP_TTL)
    cache.delete(attempts_key)
    return code


def check_otp(email: str, code: str) -> OtpResult:

    code_key, attempts_key = _otp_keys(email)
    stored = cache.get(code_key)
    if stored is None:
        return OtpResult.EXPIRED
    if secrets.compare_digest(str(stored), code):
        cache.delete_many([code_key, attempts_key])
        return OtpResult.OK

    cache.add(attempts_key, 0, OTP_TTL)
    if cache.incr(attempts_key) > OTP_MAX_ATTEMPTS:
        cache.delete_many([code_key, attempts_key])
        return OtpResult.LOCKED
    return OtpResult.WRONG


def start_otp_cooldown(email: str) -> int:

    key = make_key("users", "otp_cooldown", email.lower())
    if cache.add(key, 1, OTP_COOLDOWN):
        return 0
    return max(1, cache.ttl(key) or 1)


# refresh token blacklist(logout, rotation)
def blacklist_jti(jti: str, expires_at: int) -> None:
    """Keep the jti only until the token expires; after that it's invalid anyway."""
    ttl = int(expires_at - time.time())
    if ttl > 0:
        cache.set(make_key("users", "jwt_bl", jti), 1, ttl)


def is_jti_blacklisted(jti: str) -> bool:
    return cache.get(make_key("users", "jwt_bl", jti)) is not None

# password reset
def issue_password_reset_token(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    cache.set(make_key("users", "pwreset", token), user_id, PASSWORD_RESET_TTL)
    return token


def use_password_reset_token(token: str) -> int | None:

    key = make_key("users", "pwreset", token)
    user_id = cache.get(key)
    if user_id is None or not cache.delete(key):
        return None
    return int(user_id)
