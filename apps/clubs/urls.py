from rest_framework.routers import DefaultRouter

from apps.clubs.views import (
    ClubAnnouncementViewSet,
    ClubViewSet,
    MembershipViewSet,
)


app_name = "clubs"

router = DefaultRouter()
router.register("", ClubViewSet, basename="club")
router.register("memberships", MembershipViewSet, basename="membership")
router.register("announcements", ClubAnnouncementViewSet, basename="announcement")

urlpatterns = router.urls
