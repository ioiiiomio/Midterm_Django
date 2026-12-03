"""simplejwt's messages, listed here so makemessages puts them into our .po files.

simplejwt ships no Kazakh catalog, and its Russian one is "ru_RU", which Django
does not use for "ru". Django merges all catalogs by msgid, so translating the
same English text in apps/users/locale makes login and token errors come back in
the user's language too. Nothing imports this module; it only exists for gettext.
"""

from django.utils.translation import gettext_lazy as _


SIMPLEJWT_MESSAGES = (
    _("No active account found with the given credentials"),
    _("No active account found for the given token."),
    _("Token is invalid or expired"),
    _("Token is invalid"),
    _("Token is expired"),
    _("Token is blacklisted"),
    _("Token has wrong type"),
    _("Token has no id"),
    _("Token has no type"),
    _("Given token not valid for any token type"),
    _("Authorization header must contain two space-delimited values"),
    _("Token contained no recognizable user identification"),
    _("User not found"),
    _("User is inactive"),
    _("The user's password has been changed."),
)
