# Register your models here.
from django.contrib.admin import ModelAdmin, register
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.translation import gettext_lazy as _

from apps.users.models import Notification, StudentProfile, User


@register(User)
class UserAdmin(BaseUserAdmin):
    """User model admin configuration class."""

    list_display = (
        "id",
        "email",
        "first_name",
        "last_name",
        "role",
        "preferred_language",
        "is_email_verified",
        "is_active",
        "is_staff",
        "created_at",
    )
    list_display_links = (
        "id",
        "email",
    )
    list_filter = (
        "role",
        "preferred_language",
        "is_email_verified",
        "is_staff",
        "is_active",
    )
    search_fields = (
        "email",
        "first_name",
        "last_name",
    )
    ordering = ("id",)
    readonly_fields = (
        "last_login",
        "created_at",
        "updated_at",
    )
    filter_horizontal = (
        "groups",
        "user_permissions",
    )
    fieldsets = (
        (
            _("General information"),
            {
                "fields": (
                    "email",
                    "password",
                    ("first_name", "last_name"),
                    "role",
                    "preferred_language",
                    "is_email_verified",
                )
            },
        ),
        (
            _("Permissions"),
            {"fields": (("is_staff", "is_active", "is_superuser"), "groups", "user_permissions")},
        ),
        (
            _("Date and time information"),
            {"fields": ("last_login", "created_at", "updated_at")},
        ),
    )
    add_fieldsets = (
        (
            None,
            {"fields": ("email", ("first_name", "last_name"), "role", "password1", "password2")},
        ),
    )
    list_per_page = 50


@register(StudentProfile)
class StudentProfileAdmin(ModelAdmin):
    """Student profile admin configuration class."""

    list_display = ("id", "student_id", "user", "faculty", "year_of_study")
    list_filter = ("faculty", "year_of_study")
    search_fields = ("student_id", "user__email", "user__first_name", "user__last_name")
    # user is shown in every row: one JOIN instead of one query per row
    list_select_related = ("user",)
    autocomplete_fields = ("user",)
    readonly_fields = ("created_at", "updated_at", "deleted_at")


@register(Notification)
class NotificationAdmin(ModelAdmin):
    """Notification admin configuration class."""

    list_display = ("id", "user", "kind", "title", "read_at", "created_at")
    list_filter = ("kind", "read_at")
    search_fields = ("title", "user__email")
    list_select_related = ("user",)
    autocomplete_fields = ("user",)
    readonly_fields = ("created_at", "updated_at", "deleted_at")
