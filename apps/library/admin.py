from django.contrib import admin
from django.db.models import Count, Q, QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import Bookmark, Resource


# Subject is shared and registered in apps/tutoring/admin.py


class SoftDeleteAdminActions:
    """Soft delete / restore actions shared by both library admins (no hard delete needed)."""

    @admin.action(description=_("Soft delete selected rows"))
    def soft_delete_selected(self, request: HttpRequest, queryset: QuerySet) -> None:
        count = queryset.active().update(deleted_at=timezone.now(), updated_at=timezone.now())
        self.message_user(request, _("Soft deleted: %(count)d.") % {"count": count})

    @admin.action(description=_("Restore selected rows"))
    def restore_selected(self, request: HttpRequest, queryset: QuerySet) -> None:
        count = queryset.deleted().update(deleted_at=None, updated_at=timezone.now())
        self.message_user(request, _("Restored: %(count)d.") % {"count": count})


class BookmarkInline(admin.TabularInline):
    """Who saved this resource, right on the resource page."""

    model = Bookmark
    extra = 0
    fields = ("user", "created_at", "deleted_at")
    readonly_fields = ("created_at", "deleted_at")
    autocomplete_fields = ("user",)
    show_change_link = True

    def get_queryset(self, request: HttpRequest) -> QuerySet:
        return super().get_queryset(request).select_related("user")


@admin.register(Resource)
class ResourceAdmin(SoftDeleteAdminActions, admin.ModelAdmin):
    """Admin settings for resources."""

    list_display = (
        "title",
        "subject",
        "resource_type",
        "uploader",
        "download_count",
        "bookmarks_count",
        "file_size",
        "created_at",
        "deleted_at",
    )
    list_filter = ("resource_type", "subject", "created_at", "deleted_at")
    search_fields = ("title", "description", "uploader__email")
    readonly_fields = (
        "download_count",
        "file_size",
        "page_count",
        "created_at",
        "updated_at",
        "deleted_at",
    )
    list_select_related = ("subject", "uploader")
    autocomplete_fields = ("subject", "uploader")
    date_hierarchy = "created_at"
    list_per_page = 50
    fieldsets = (
        (None, {"fields": ("title", "description", "resource_type", "subject")}),
        (_("File"), {"fields": ("file", "file_size", "page_count")}),
        (_("Ownership and stats"), {"fields": ("uploader", "download_count")}),
        (_("Dates"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )
    inlines = (BookmarkInline,)
    actions = ("soft_delete_selected", "restore_selected")

    def get_queryset(self, request: HttpRequest) -> QuerySet:
        # one COUNT in the list query instead of one query per row
        return (
            super()
            .get_queryset(request)
            .annotate(
                active_bookmarks=Count(
                    "bookmarks", filter=Q(bookmarks__deleted_at__isnull=True)
                )
            )
        )

    @admin.display(description=_("bookmarks"), ordering="active_bookmarks")
    def bookmarks_count(self, obj: Resource) -> int:
        return obj.active_bookmarks


@admin.register(Bookmark)
class BookmarkAdmin(SoftDeleteAdminActions, admin.ModelAdmin):
    """Admin settings for bookmarks."""

    list_display = ("user", "resource", "created_at", "deleted_at")
    list_filter = ("created_at", "deleted_at", "resource__subject")
    search_fields = ("user__email", "resource__title")
    list_select_related = ("user", "resource")
    autocomplete_fields = ("user", "resource")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    date_hierarchy = "created_at"
    fieldsets = (
        (None, {"fields": ("user", "resource")}),
        (_("Dates"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )
    actions = ("soft_delete_selected", "restore_selected")
