from rest_framework.routers import DefaultRouter

from .views import EventRegistrationViewSet, EventViewSet, EventWaitlistViewSet


router = DefaultRouter()
router.register("events", EventViewSet, basename="event")
router.register("registrations", EventRegistrationViewSet, basename="registration")
router.register("waitlist", EventWaitlistViewSet, basename="waitlist")
urlpatterns = router.urls
