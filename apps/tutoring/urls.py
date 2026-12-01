from rest_framework.routers import DefaultRouter

from apps.tutoring.views import (
    BookingViewSet,
    ReviewViewSet,
    TutoringSessionViewSet,
    TutorProfileViewSet,
)


router = DefaultRouter()
router.register("tutors", TutorProfileViewSet, basename="tutor")
router.register("sessions", TutoringSessionViewSet, basename="session")
router.register("bookings", BookingViewSet, basename="booking")
router.register("reviews", ReviewViewSet, basename="review")

urlpatterns = router.urls
