from rest_framework.routers import DefaultRouter

from .views import BookmarkViewSet, ResourceViewSet, SubjectViewSet


router = DefaultRouter()
router.register("resources", ResourceViewSet, basename="resource")
router.register("bookmarks", BookmarkViewSet, basename="bookmark")
router.register("subjects", SubjectViewSet, basename="subject")

urlpatterns = router.urls
