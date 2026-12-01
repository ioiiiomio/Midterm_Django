"""
URL configuration for settings project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.users.views import home


urlpatterns = [
    path("admin/", admin.site.urls),
    path("", home, name="home"),
    path("users/", include("apps.users.urls")),
    path("tutoring/", include("apps.tutoring.legacy_urls")),
    path("clubs/", include("apps.clubs.urls")),
    path("library/", include("apps.library.urls")),
    path("events/", include("apps.events.urls")),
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

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
