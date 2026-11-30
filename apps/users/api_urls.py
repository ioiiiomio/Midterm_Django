from rest_framework.routers import SimpleRouter

from apps.users.views import AuthViewSet, UserViewSet


# SimpleRouter (no API root page): UserViewSet sits at the app root (/api/v1/users/),
# and in Sprint 1 its list endpoint would collide with DefaultRouter's root page.
router = SimpleRouter()
router.register("auth", AuthViewSet, basename="auth")
router.register("", UserViewSet, basename="user")

urlpatterns = router.urls
