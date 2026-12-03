from rest_framework.routers import DefaultRouter

from apps.clubs.views import (
    ClubAnnouncementViewSet,
    ClubViewSet,
    MembershipViewSet,
)


# Mounted at /api/v1/clubs/ (namespace "clubs_api") in settings/urls.py.
# Each ViewSet gets its own prefix: with "" the club detail route (<pk>/)
# would also match "memberships/" and "announcements/".
router = DefaultRouter()
router.register("clubs", ClubViewSet, basename="club")
router.register("memberships", MembershipViewSet, basename="membership")
router.register("announcements", ClubAnnouncementViewSet, basename="announcement")

urlpatterns = router.urls
