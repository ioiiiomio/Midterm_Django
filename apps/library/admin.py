from django.contrib import admin

from .models import Bookmark, Resource


# Subject is shared and registered in apps/tutoring/admin.py


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    """Admin settings for resources."""

    list_display = (
        "title",
        "subject",
        "resource_type",
        "uploader",
        "download_count",
        "created_at",
        "deleted_at",
    )
    search_fields = ("title", "description", "uploader__email")
    list_filter = ("subject", "resource_type", "created_at")
    readonly_fields = ("download_count", "created_at", "updated_at")
    list_select_related = ("subject", "uploader")
    list_per_page = 50


@admin.register(Bookmark)
class BookmarkAdmin(admin.ModelAdmin):
    """Admin settings for bookmarks."""

    list_display = ("user", "resource", "created_at", "deleted_at")
    list_filter = ("created_at", "resource__subject")
    search_fields = ("user__email", "resource__title")
    list_select_related = ("user", "resource")
    autocomplete_fields = ("user", "resource")
    readonly_fields = ("created_at", "updated_at")
