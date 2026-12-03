from typing import Any

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission


def admin(user: Any) -> Any:
    return user.is_superuser or user.role == "admin"


class IsOrganizerOrAdmin(BasePermission):
    message = _("You do not have permission to perform this action.")

    def has_permission(self, request: Any, view: Any) -> Any:
        return request.user.is_authenticated

    def has_object_permission(self, request: Any, view: Any, obj: Any) -> Any:
        if view.action in {"retrieve", "register", "cancel_registration", "join_waitlist"}:
            return True
        event = getattr(obj, "event", obj)
        return event.organizer_id == request.user.pk or admin(request.user)


class IsRegistrantOrOrganizer(BasePermission):
    message = _("You do not have permission to perform this action.")

    def has_permission(self, request: Any, view: Any) -> Any:
        return request.user.is_authenticated

    def has_object_permission(self, request: Any, view: Any, obj: Any) -> Any:
        if view.action == "check_in":
            return obj.event.organizer_id == request.user.pk or admin(request.user)
        return (
            obj.student_id == request.user.pk
            or obj.event.organizer_id == request.user.pk
            or admin(request.user)
        )
