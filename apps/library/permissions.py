"""Who may do what in the library.

Plain functions for now (used by the template views). Sprint 1 adds the DRF
permission classes (CanUploadResource, IsUploaderOrAdmin) here, built on them.
"""

from django.contrib.auth.models import AnonymousUser

from apps.abstracts.permissions import is_admin
from apps.users.models import User

from .models import Resource


UPLOADER_ROLES = (User.Role.TUTOR, User.Role.ADMIN)


def can_upload(user: User | AnonymousUser) -> bool:
    """Tutors and admins upload study materials; students browse and download."""
    return user.is_authenticated and (user.role in UPLOADER_ROLES or is_admin(user))


def can_manage(user: User | AnonymousUser, resource: Resource) -> bool:
    """Edit / delete: the uploader or an admin."""
    return user.is_authenticated and (resource.uploader_id == user.pk or is_admin(user))
