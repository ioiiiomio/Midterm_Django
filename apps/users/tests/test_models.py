from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Model
from django.test import TestCase
from django.utils import translation

from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import PASSWORD, make_user


class UserModelTests(TestCase):
    def test_superuser_is_verified_admin(self) -> None:
        admin = User.objects.create_superuser(
            email="admin@kbtu.kz", password=PASSWORD, first_name="A", last_name="B"
        )

        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertTrue(admin.is_email_verified)

    def test_new_user_defaults(self) -> None:
        user = User.objects.create_user(
            email="new@kbtu.kz", password=PASSWORD, first_name="A", last_name="B"
        )

        self.assertEqual(user.preferred_language, User.Language.EN)
        self.assertFalse(user.is_email_verified)

    def test_manager_active_hides_soft_deleted_users(self) -> None:
        kept = make_user()
        gone = make_user(email="gone@kbtu.kz")
        gone.soft_delete()

        self.assertQuerySetEqual(User.objects.active(), [kept])
        self.assertQuerySetEqual(User.objects.deleted(), [gone])

    def test_bulk_soft_delete_blocks_login_and_restore_undoes_it(self) -> None:
        user = make_user()

        User.objects.filter(pk=user.pk).soft_delete()
        user.refresh_from_db()
        self.assertIsNotNone(user.deleted_at)
        self.assertFalse(user.is_active)

        User.objects.filter(pk=user.pk).restore()
        user.refresh_from_db()
        self.assertIsNone(user.deleted_at)
        self.assertTrue(user.is_active)

    def test_full_clean_lowercases_email(self) -> None:
        user = make_user()
        user.email = "Student@KBTU.kz"

        user.full_clean()

        self.assertEqual(user.email, "student@kbtu.kz")


class StudentProfileTests(TestCase):
    def test_student_can_have_profile(self) -> None:
        profile = StudentProfile(
            user=make_user(), student_id="23B031234", faculty="SITE", year_of_study=2
        )

        profile.full_clean()

    def test_tutor_cannot_have_student_profile(self) -> None:
        profile = StudentProfile(
            user=make_user(role=User.Role.TUTOR),
            student_id="23B031234",
            faculty="SITE",
            year_of_study=2,
        )

        with self.assertRaises(ValidationError):
            profile.full_clean()

    def test_year_of_study_range(self) -> None:
        profile = StudentProfile(
            user=make_user(), student_id="23B031234", faculty="SITE", year_of_study=5
        )

        with self.assertRaises(ValidationError):
            profile.full_clean()

    def test_student_id_is_letters_and_digits(self) -> None:
        for student_id in ("24-B 030001", "24B030001\n", "24Б030001"):
            profile = StudentProfile(student_id=student_id, faculty="SITE", year_of_study=2)
            with self.subTest(student_id), self.assertRaises(ValidationError) as caught:
                profile.clean_fields(exclude=("user",))
            self.assertIn("student_id", caught.exception.error_dict)


class NotificationTests(TestCase):
    def test_mark_read(self) -> None:
        notification = Notification.objects.create(user=make_user(), title="Hello")
        self.assertFalse(notification.is_read)

        notification.mark_read()
        first_read_at = notification.read_at
        notification.mark_read()

        self.assertTrue(notification.is_read)
        self.assertEqual(notification.read_at, first_read_at)


class MetaTests(TestCase):
    """Ordering, help text and database constraints (E1-01)."""

    MODELS = (User, StudentProfile, Notification)

    def assert_refused(self, constraint: str, model: type[Model], **values: object) -> None:
        """The database itself refuses the row, even without forms and serializers."""
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            model.objects.update(**values)
        self.assertIn(constraint, str(caught.exception))

    def setUp(self) -> None:
        self.user = make_user()
        StudentProfile.objects.create(
            user=self.user, student_id="24B030001", faculty="SITE", year_of_study=2
        )
        Notification.objects.create(user=self.user, title="Hello")

    def test_default_ordering_is_set_and_unique(self) -> None:
        # the last key is unique, so pages never repeat or skip a row
        for model in self.MODELS:
            last = model._meta.ordering[-1].lstrip("-")
            self.assertTrue(model._meta.get_field(last).unique, model.__name__)

    def test_every_own_field_has_help_text(self) -> None:
        inherited = {"id", "password", "last_login", "created_at", "updated_at", "deleted_at"}
        for model in self.MODELS:
            for field in model._meta.local_fields:
                if field.name not in inherited:
                    self.assertTrue(field.help_text, f"{model.__name__}.{field.name}")

    def test_field_texts_are_translated(self) -> None:
        for language in ("ru", "kk"):
            with translation.override(language):
                for model in self.MODELS:
                    for field in model._meta.local_fields:
                        if field.help_text and field.name != "password":
                            # a missing translation falls back to the English text
                            self.assertRegex(str(field.help_text), "[а-яё]", field.name)

    def test_same_email_in_another_case_is_refused(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            # skips create_user(), which would lowercase the email
            User.objects.create(email="STUDENT@kbtu.kz", first_name="A", last_name="B")

    def test_unknown_choices_are_refused(self) -> None:
        self.assert_refused("users_user_valid_role", User, role="dean")
        self.assert_refused("users_user_valid_language", User, preferred_language="kz")
        self.assert_refused("users_notif_valid_kind", Notification, kind="spam")

    def test_constraints_know_every_choice(self) -> None:
        """Meta repeats the choices by hand: a new choice must be added there too."""
        for role in User.Role.values:
            User.objects.update(role=role)
        for language in User.Language.values:
            User.objects.update(preferred_language=language)
        for kind in Notification.Kind.values:
            Notification.objects.update(kind=kind)
        for year in range(StudentProfile.MIN_YEAR, StudentProfile.MAX_YEAR + 1):
            StudentProfile.objects.update(year_of_study=year)

    def test_blank_values_and_wrong_year_are_refused(self) -> None:
        self.assert_refused("users_notif_title_not_blank", Notification, title="")
        self.assert_refused("users_profile_id_not_blank", StudentProfile, student_id="")
        for year in (StudentProfile.MIN_YEAR - 1, StudentProfile.MAX_YEAR + 1):
            self.assert_refused("users_profile_valid_year", StudentProfile, year_of_study=year)
