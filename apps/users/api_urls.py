from rest_framework.routers import SimpleRouter

from apps.users.views import (
    AuthViewSet,
    NotificationViewSet,
    StudentProfileViewSet,
    UserViewSet,
)


router = SimpleRouter()
router.register("auth", AuthViewSet, basename="auth")
router.register("student-profiles", StudentProfileViewSet, basename="student-profile")
router.register("notifications", NotificationViewSet, basename="notification")
router.register("", UserViewSet, basename="user")

urlpatterns = router.urls
