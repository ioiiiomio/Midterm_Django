from typing import Any

from django.utils.translation import gettext_lazy as _
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.users.cache import blacklist_jti, is_jti_blacklisted


class CampusRefreshToken(RefreshToken):

    def verify(self, *args: Any, **kwargs: Any) -> None:
        super().verify(*args, **kwargs)
        if is_jti_blacklisted(self["jti"]):
            raise TokenError(_("This token has been revoked. Log in again."))

    def blacklist(self) -> None:
        blacklist_jti(self["jti"], self["exp"])
