from django.utils.translation import gettext_lazy as _
from drf_spectacular.contrib.rest_framework_simplejwt import SimpleJWTScheme
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.tokens import Token

from apps.users.cache import is_jti_blacklisted


class CampusJWTAuthentication(JWTAuthentication):
    """simplejwt Bearer auth that also rejects access tokens revoked by logout.

    Logout puts the access token's jti into the same Redis blacklist as the refresh
    token (users:jwt_bl:<jti>, kept until the token expires), so the token stops
    working at once instead of living on for up to 15 minutes.
    """

    def get_validated_token(self, raw_token: bytes) -> Token:
        token = super().get_validated_token(raw_token)
        if is_jti_blacklisted(token["jti"]):
            raise InvalidToken(_("This token has been revoked. Log in again."))
        return token


class CampusJWTScheme(SimpleJWTScheme):
    """Swagger: the same Bearer scheme (and Authorize button) as plain simplejwt."""

    target_class = "apps.users.authentication.CampusJWTAuthentication"
