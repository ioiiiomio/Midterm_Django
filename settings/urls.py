"""Root URLs: admin, the v1 API of every app and the API docs.

The midterm HTML pages are gone; everything goes through /api/v1/.
"""
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


urlpatterns = [
    path("", RedirectView.as_view(pattern_name="swagger", permanent=False), name="home"),
    path("admin/", admin.site.urls),
    # API v1
    path("api/v1/users/", include(("apps.users.api_urls", "users_api"))),
    path("api/v1/events/", include(("apps.events.api_urls", "events_api"))),
    path("api/v1/clubs/", include(("apps.clubs.api_urls", "clubs_api"))),
    path("api/v1/library/", include(("apps.library.api_urls", "library_api"))),
    path("api/v1/tutoring/", include(("apps.tutoring.api_urls", "tutoring_api"))),
    # API docs
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger"),
]

# MEDIA_ROOT is deliberately NOT served: library files are private and only go out
# through GET /api/v1/library/resources/<id>/download/ (auth + rate limit).
