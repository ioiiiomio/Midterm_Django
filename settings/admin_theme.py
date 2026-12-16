"""django-unfold: look and sidebar of /admin/ (https://unfoldadmin.com/docs/).

Nothing here changes what an admin may do: every link asks the model's own "view"
permission, and the pages check it again.
"""

from collections.abc import Callable

from django.http import HttpRequest
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _


def can_view(app: str, model: str) -> Callable[[HttpRequest], bool]:
    return lambda request: request.user.has_perm(f"{app}.view_{model}")


def model_link(title: str, icon: str, app: str, model: str) -> dict[str, object]:
    """Sidebar item. Icon names: https://fonts.google.com/icons"""
    return {
        "title": title,
        "icon": icon,
        "link": reverse_lazy(f"admin:{app}_{model}_changelist"),
        "permission": can_view(app, model),
    }


# A new model gets a line here, otherwise it is missing from the sidebar
# (apps/abstracts/tests/test_admin_theme.py checks that).
NAVIGATION = [
    {
        "items": [
            {"title": _("Home"), "icon": "home", "link": reverse_lazy("admin:index")},
            {"title": _("API docs"), "icon": "api", "link": reverse_lazy("swagger")},
        ],
    },
    {
        "title": _("Users"),
        "separator": True,
        "items": [
            model_link(_("Users"), "person", "users", "user"),
            model_link(_("Student profiles"), "school", "users", "studentprofile"),
            model_link(_("Notifications"), "notifications", "users", "notification"),
            model_link(_("Groups"), "group", "auth", "group"),
        ],
    },
    {
        "title": _("Events"),
        "separator": True,
        "items": [
            model_link(_("Events"), "event", "events", "event"),
            model_link(
                _("Event registrations"), "how_to_reg", "events", "eventregistration"
            ),
            model_link(
                _("Waitlist entries"), "hourglass_top", "events", "eventwaitlistentry"
            ),
        ],
    },
    {
        "title": _("Clubs"),
        "separator": True,
        "items": [
            model_link(_("Clubs"), "groups", "clubs", "club"),
            model_link(_("Memberships"), "badge", "clubs", "membership"),
            model_link(_("Club announcements"), "campaign", "clubs", "clubannouncement"),
        ],
    },
    {
        "title": _("Library"),
        "separator": True,
        "items": [
            model_link(_("Resources"), "menu_book", "library", "resource"),
            model_link(_("Bookmarks"), "bookmark", "library", "bookmark"),
        ],
    },
    {
        "title": _("Tutoring"),
        "separator": True,
        "items": [
            model_link(_("Subjects"), "category", "tutoring", "subject"),
            model_link(_("Tutor profiles"), "co_present", "tutoring", "tutorprofile"),
            model_link(
                _("Tutoring sessions"), "calendar_month", "tutoring", "tutoringsession"
            ),
            model_link(_("Bookings"), "event_seat", "tutoring", "booking"),
            model_link(_("Reviews"), "star", "tutoring", "review"),
        ],
    },
]

UNFOLD = {
    "SITE_TITLE": "KBTU CampusHub",
    "SITE_HEADER": "KBTU CampusHub",
    "SITE_SUBHEADER": _("Administration"),
    "SITE_SYMBOL": "school",
    "SITE_URL": reverse_lazy("swagger"),
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": False,
    "BORDER_RADIUS": "8px",
    "COLORS": {
        # blue instead of unfold's purple
        "primary": {
            "50": "oklch(97% .014 254.604)",
            "100": "oklch(93.2% .032 255.585)",
            "200": "oklch(88.2% .059 254.128)",
            "300": "oklch(80.9% .105 251.813)",
            "400": "oklch(70.7% .165 254.624)",
            "500": "oklch(62.3% .214 259.815)",
            "600": "oklch(54.6% .245 262.881)",
            "700": "oklch(48.8% .243 264.376)",
            "800": "oklch(42.4% .199 265.638)",
            "900": "oklch(37.9% .146 265.522)",
            "950": "oklch(28.2% .091 267.935)",
        },
    },
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": NAVIGATION,
    },
}

# unfold ships no ru / kk catalogs. Its visible texts are listed here so makemessages
# puts them into locale/ (same trick as apps/users/jwt_messages.py).
UNFOLD_MESSAGES = (
    _("Search apps and models..."),
    _("Type to search"),
    _("Apply Filters"),
    _("Clear all filters"),
    _("Reset filters"),
    _("No results found"),
    _("This page yielded into no results."),
    _("Nothing matched your search"),
    _("Recent searches"),
    _("Select action to run"),
    _("Select action"),
    _("Run"),
    _("Select record"),
    _("Select"),
    _("Navigate"),
    _("Cancel"),
    _("Close"),
    _("General"),
    _("Choose file to upload"),
    _("Welcome back to"),
    _("Return to site"),
    _("View site"),
    _("Light"),
    _("Dark"),
    _("True"),
    _("False"),
    _("Recent actions"),
    _("Toggle sorting"),
    _("Remove from sorting"),
    _("Yes, I’m sure"),
    _("No, take me back"),
    _("Summary"),
    _("Objects"),
    _("This item will be deleted."),
    _("Click to cancel"),
    _("You have been successfully logged out from the administration"),
)
