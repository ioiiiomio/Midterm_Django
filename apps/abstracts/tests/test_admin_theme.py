"""The unfold admin: every model uses it, is in the sidebar, and its pages open."""

import re
from io import StringIO

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from unfold.admin import ModelAdmin

from apps.abstracts.testing import clear_cache
from apps.users.tests.helpers import PASSWORD, make_admin, make_user


def admin_url(model: type, page: str, *args: object) -> str:
    return reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_{page}", args=args)


class AdminThemeTests(TestCase):
    def setUp(self) -> None:
        clear_cache()
        self.admin = make_admin()
        self.admin.is_staff = self.admin.is_superuser = True
        self.admin.save()
        self.client.force_login(self.admin)

    def test_every_model_admin_uses_unfold(self) -> None:
        for model, model_admin in admin.site._registry.items():
            self.assertIsInstance(model_admin, ModelAdmin, model.__name__)

    def test_every_model_is_in_the_sidebar_once(self) -> None:
        links = [
            str(item["link"])
            for group in settings.UNFOLD["SIDEBAR"]["navigation"]
            for item in group["items"]
        ]
        for model in admin.site._registry:
            self.assertEqual(links.count(admin_url(model, "changelist")), 1, model.__name__)

    def test_every_page_opens(self) -> None:
        call_command("seed_demo", stdout=StringIO())
        Group.objects.create(name="Librarians")
        for model, model_admin in admin.site._registry.items():
            row = model.objects.first()
            pages = [admin_url(model, "changelist"), admin_url(model, "change", row.pk)]
            request = type("Request", (), {"user": self.admin})()
            if model_admin.has_add_permission(request):
                pages.append(admin_url(model, "add"))
            for url in [*pages, reverse("admin:index")]:
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)

    def test_sidebar_follows_the_admins_language(self) -> None:
        # not ?lang=: Django's lists redirect away from parameters they don't know
        titles = {"en": "Tutoring sessions", "ru": "Занятия с репетитором",
                  "kk": "Репетитор сабақтары"}
        for language, title in titles.items():
            self.admin.preferred_language = language
            self.admin.save()
            clear_cache()  # the cached language is dropped on commit, not in a TestCase
            with self.subTest(language=language):
                self.assertContains(self.client.get("/admin/users/user/"), title)

    def test_login_without_next_opens_the_admin(self) -> None:
        self.client.logout()

        response = self.client.post(
            reverse("admin:login"), {"username": self.admin.email, "password": PASSWORD}
        )

        self.assertRedirects(response, reverse("admin:index"))

    def test_staff_sees_only_the_models_they_may_open(self) -> None:
        librarian = make_user("librarian@kbtu.kz", is_staff=True)
        librarian.user_permissions.add(Permission.objects.get(codename="view_resource"))
        self.client.force_login(librarian)

        page = self.client.get(reverse("admin:index")).content.decode()

        self.assertIn("/admin/library/resource/", page)
        self.assertNotIn("/admin/users/user/", page)
        self.assertEqual(self.client.get("/admin/users/user/").status_code, 403)

    def test_nothing_is_loaded_from_the_internet(self) -> None:
        """The defense is offline: fonts, icons and scripts come from our own static files."""
        for url in (reverse("admin:index"), "/admin/users/user/", "/admin/events/event/add/"):
            page = self.client.get(url).content.decode()
            loaded = re.findall(r'<(?:script|link|img)[^>]+(?:src|href)="(https?:)?//', page)
            self.assertEqual(loaded, [], url)
