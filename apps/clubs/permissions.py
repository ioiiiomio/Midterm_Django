from django.db.models import Model
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.abstracts.permissions import is_admin
from apps.clubs.models import Club, ClubAnnouncement, Membership


def _resolve_club(obj: Model) -> Club | None:
    if isinstance(obj, Club):
        return obj
    if isinstance(obj, (Membership, ClubAnnouncement)):
        return obj.club
    return None


def _is_president(user: Model, club: Club) -> bool:
    return (
        club.president_id == user.pk
        or Membership.objects.active()
        .filter(
            club=club,
            user=user,
            status=Membership.Status.APPROVED,
            role=Membership.Role.PRESIDENT,
        )
        .exists()
    )


def _is_officer_or_president(user: Model, club: Club) -> bool:
    return (
        club.president_id == user.pk
        or Membership.objects.active()
        .filter(
            club=club,
            user=user,
            status=Membership.Status.APPROVED,
            role__in=(Membership.Role.PRESIDENT, Membership.Role.OFFICER),
        )
        .exists()
    )


class IsClubPresidentOrAdmin(BasePermission):
    """Allows only the club president or an admin."""

    message = _("Only the club president or an administrator can perform this action.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if is_admin(request.user):
            return True
        club = _resolve_club(obj)
        if club is None:
            return False
        return _is_president(request.user, club)


class IsClubMember(BasePermission):
    """Allows approved club members to read announcements; author or president to modify."""

    message = _("You must be an approved member of this club.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False
        if is_admin(request.user):
            return True

        club_id = request.query_params.get("club") or request.data.get("club")
        if club_id is not None:
            # ?club=abc must be a 403, not a 500 from filter(club_id="abc")
            if not str(club_id).isdigit():
                return False
            return (
                Membership.objects.active()
                .filter(
                    club_id=club_id,
                    user=request.user,
                    status=Membership.Status.APPROVED,
                )
                .exists()
            )

        return getattr(view, "detail", False)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if is_admin(request.user):
            return True
        club = _resolve_club(obj)
        if club is None:
            return False

        is_member = (
            Membership.objects.active()
            .filter(
                club=club,
                user=request.user,
                status=Membership.Status.APPROVED,
            )
            .exists()
        )

        if request.method in SAFE_METHODS:
            return is_member

        if isinstance(obj, ClubAnnouncement):
            return obj.author_id == request.user.pk or _is_president(request.user, club)
        return _is_president(request.user, club)


class IsClubOfficerOrPresident(BasePermission):
    """Allows club officers, the club president, or admins to manage join requests."""

    message = _("Only club officers, the president, or an administrator can perform this action.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if is_admin(request.user):
            return True
        club = _resolve_club(obj)
        if club is None:
            return False
        return _is_officer_or_president(request.user, club)
