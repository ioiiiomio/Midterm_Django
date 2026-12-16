"""Demo data for every app, for local runs and the defense (task 6.1).

    python manage.py seed_demo
    docker compose exec web python manage.py seed_demo

Runs seed_tutoring first (same accounts, same password), then adds student
profiles, notifications, clubs, events and library data, so every model of every
app has rows. Safe to run again: rows are matched by name/title and updated,
nothing is duplicated, and dates are moved with queryset.update() so a re-run
doesn't send "event changed" emails to the registered students.

    python manage.py seed_demo --flush   # empty the database first (local only)
"""

from argparse import ArgumentParser
from datetime import datetime, timedelta
from io import BytesIO
from typing import Any

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from pypdf import PdfWriter

from apps.clubs.cache import invalidate_club_lists
from apps.clubs.models import Club, ClubAnnouncement, Membership
from apps.events.models import Event, EventRegistration, EventWaitlistEntry
from apps.library.models import Bookmark, Resource
from apps.tutoring.management.commands.seed_tutoring import (
    DEFAULT_DEMO_PASSWORD,
)
from apps.tutoring.management.commands.seed_tutoring import (
    Command as TutoringSeed,
)
from apps.tutoring.models import Subject
from apps.users.models import Notification, StudentProfile, User


class Command(BaseCommand):
    help = "Create demo data for all apps (runs seed_tutoring first)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--password",
            default=DEFAULT_DEMO_PASSWORD,
            help="Password assigned to all demo accounts (local development only).",
        )
        parser.add_argument(
            "--flush",
            action="store_true",
            help="Delete ALL data in the database before seeding (local only).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        password = options["password"]
        if options["flush"]:
            call_command("flush", interactive=False, verbosity=0)
            self.stdout.write(self.style.WARNING("Database emptied (--flush)."))
        call_command("seed_tutoring", password=password, stdout=self.stdout)

        with transaction.atomic():
            users = self._users(password)
            self._profiles(users)
            self._notifications(users)
            clubs = self._clubs(users)
            self._events(users, clubs)
            self._library(users)

        # Lists cached before seeding would hide the new rows for up to a minute.
        # (Events and library clear their own caches through signals.)
        invalidate_club_lists()

        self.stdout.write(self.style.SUCCESS("\nAll demo data is ready."))
        self.stdout.write(f"Demo accounts (password: {password}):")
        for user in users.values():
            self.stdout.write(
                f"  {user.email:<40} {user.role:<8} language: {user.preferred_language}"
            )
        self.stdout.write(
            f"Clubs: {Club.objects.active().count()}, "
            f"events: {Event.objects.active().count()}, "
            f"library resources: {Resource.objects.active().count()}"
        )
        self.stdout.write(
            "Live demo ideas: approve demo.student3's request to Chess Club "
            "(log in as demo.student), register for 'Hackathon kickoff' (full, "
            "shows waitlist_available), cancel demo.student's seat there (demo.student4 gets "
            "it from the waitlist), check in at 'Campus cleanup' (already started)."
        )

    # ---- users ----------------------------------------------------------------

    @staticmethod
    def _users(password: str) -> dict[str, User]:
        by_email = {
            user.email: user
            for user in User.objects.filter(
                email__startswith="demo.", email__endswith="@example.com"
            )
        }
        third = TutoringSeed._user(
            "demo.student3@example.com", "Timur", "Student", User.Role.STUDENT, password
        )
        # waits for a seat at the full event
        fourth = TutoringSeed._user(
            "demo.student4@example.com", "Dana", "Student", User.Role.STUDENT, password
        )
        users = {
            "admin": by_email["demo.admin@example.com"],
            "student": by_email["demo.student@example.com"],
            "student2": by_email["demo.student2@example.com"],
            "student3": third,
            "student4": fourth,
            "tutor": by_email["demo.programming.tutor@example.com"],
        }
        # one demo account per language, to show the language middleware
        languages = {"student": "en", "student2": "ru", "student3": "kk"}
        for key, language in languages.items():
            User.objects.filter(pk=users[key].pk).update(preferred_language=language)
            users[key].preferred_language = language
        return users

    # ---- student profiles and notifications ------------------------------------

    @staticmethod
    def _profiles(users: dict[str, User]) -> None:
        profiles = (
            ("student", "24B030001", "School of IT and Engineering", 3),
            ("student2", "24B030002", "Business School", 2),
            ("student3", "24B030003", "School of Applied Mathematics", 1),
            ("student4", "24B030004", "School of IT and Engineering", 2),
        )
        for key, student_id, faculty, year in profiles:
            StudentProfile.objects.update_or_create(
                user=users[key],
                defaults={
                    "student_id": student_id,
                    "faculty": faculty,
                    "year_of_study": year,
                    "deleted_at": None,
                },
            )

    @staticmethod
    def _notifications(users: dict[str, User]) -> None:
        # in-app only: notify() would also send emails
        kinds = Notification.Kind
        now = timezone.now()
        # One notification per kind, read and unread, so ?kind= and ?unread= both have
        # something to show. A re-run puts read_at back to what it is here.
        notices = (
            ("student", kinds.SYSTEM, "Welcome to CampusHub", "Your email is confirmed.", now),
            ("student", kinds.CLUBS, "New join request", "Timur asked to join Chess Club.", None),
            ("student", kinds.TUTORING, "Booking confirmed", "Your seat is reserved.", None),
            ("student2", kinds.EVENTS, "Event reminder", "Chess night starts tomorrow.", None),
            ("student3", kinds.LIBRARY, "New material", "New notes in Algebra and Calculus.", None),
        )
        for key, kind, title, body, read_at in notices:
            Notification.objects.update_or_create(
                user=users[key],
                title=title,
                defaults={"kind": kind, "body": body, "read_at": read_at, "deleted_at": None},
            )

    # ---- clubs ----------------------------------------------------------------

    def _clubs(self, users: dict[str, User]) -> dict[str, Club]:
        chess = self._club(
            "Chess Club",
            "Weekly rapid tournaments and openings practice. All levels welcome.",
            Club.Category.ACADEMIC,
            users["student"],
        )
        robotics = self._club(
            "Robotics Lab",
            "We build line followers and robot arms for student competitions.",
            Club.Category.SCIENCE,
            users["student2"],
        )
        self._club(
            "Volleyball Team",
            "Training twice a week in the sports hall, friendly games on Saturdays.",
            Club.Category.SPORTS,
            users["student3"],
        )

        # Chess: student2 is an officer, student3 waits for approval (approve it live)
        self._membership(
            chess, users["student2"], Membership.Status.APPROVED, Membership.Role.OFFICER
        )
        self._membership(
            chess, users["student3"], Membership.Status.PENDING, Membership.Role.MEMBER
        )
        # Robotics: student is a member
        self._membership(
            robotics, users["student"], Membership.Status.APPROVED, Membership.Role.MEMBER
        )

        ClubAnnouncement.objects.update_or_create(
            club=chess,
            title="Friday tournament",
            defaults={
                "author": users["student"],
                "body": (
                    "Rapid tournament on Friday at 18:00, room 301. "
                    "Bring your own clock if you have one."
                ),
                "is_pinned": True,
                "deleted_at": None,
            },
        )
        ClubAnnouncement.objects.update_or_create(
            club=robotics,
            title="Parts order",
            defaults={
                "author": users["student2"],
                "body": "We are ordering servos this week; tell us what your team needs.",
                "is_pinned": False,
                "deleted_at": None,
            },
        )
        return {"chess": chess, "robotics": robotics}

    @staticmethod
    def _club(name: str, description: str, category: str, president: User) -> Club:
        club = Club.objects.active().filter(name=name).first()
        if club is None:
            club = Club(name=name)
        club.description = description
        club.category = category
        club.president = president
        club.save()
        Membership.objects.update_or_create(
            club=club,
            user=president,
            defaults={"status": Membership.Status.APPROVED, "role": Membership.Role.PRESIDENT},
        )
        return club

    @staticmethod
    def _membership(club: Club, user: User, status: str, role: str) -> None:
        Membership.objects.update_or_create(
            club=club, user=user, defaults={"status": status, "role": role, "deleted_at": None}
        )

    # ---- events ---------------------------------------------------------------

    def _events(self, users: dict[str, User], clubs: dict[str, Club]) -> None:
        now = timezone.now()
        day = now.replace(minute=0, second=0, microsecond=0)

        # open: plenty of seats, register live
        career = self._event(
            "Career fair",
            "Meet companies hiring interns: banks, telecom, startups.",
            day + timedelta(days=3, hours=2),
            "Main hall",
            Event.Category.ACADEMIC,
            users["admin"],
            capacity=50,
        )
        # full: register returns waitlist_available, join_waitlist works
        hackathon = self._event(
            "Hackathon kickoff",
            "24-hour hackathon, teams of 3-4. Seats are limited by the room.",
            day + timedelta(days=5),
            "Room 402",
            Event.Category.CAMPUS,
            users["student2"],
            capacity=2,
            club=clubs["robotics"],
        )
        # starts within 24 h: picked up by send_event_reminders
        chess_night = self._event(
            "Chess night",
            "Blitz games and pizza.",
            now + timedelta(hours=20),
            "Room 301",
            Event.Category.CAMPUS,
            users["student"],
            capacity=20,
            club=clubs["chess"],
        )
        # already started: the organizer can check people in
        cleanup = self._event(
            "Campus cleanup",
            "Volunteering: we clean the park next to the campus. Gloves provided.",
            now - timedelta(hours=1),
            "Main entrance",
            Event.Category.VOLUNTEERING,
            users["admin"],
            capacity=30,
        )
        self._event(
            "New Year party",
            "Music, games and a photo zone.",
            day + timedelta(days=14),
            "Student center",
            Event.Category.HOLIDAYS,
            users["admin"],
            capacity=200,
        )

        self._register(career, users["student"])
        self._register(hackathon, users["student"])
        self._register(hackathon, users["student3"])
        self._register(chess_night, users["student2"])
        self._register(cleanup, users["student"])
        self._register(cleanup, users["student2"])
        # Put the full event back as it was: after a live "cancel -> promotion" demo
        # student4 has a seat and the queue is empty. No signals here, so no emails.
        EventRegistration.objects.filter(event=hackathon).exclude(
            student__in=(users["student"], users["student3"])
        ).soft_delete()
        EventWaitlistEntry.objects.filter(event=hackathon).delete()
        # a student, not a tutor: only students can be promoted to a free seat
        EventWaitlistEntry.objects.create(
            event=hackathon, student=users["student4"], position=1
        )

    @staticmethod
    def _event(
        title: str,
        description: str,
        date: datetime,
        location: str,
        category: str,
        organizer: User,
        *,
        capacity: int,
        club: Club | None = None,
    ) -> Event:
        event = Event.objects.active().filter(title=title, organizer=organizer).first()
        if event is None:
            return Event.objects.create(
                title=title,
                description=description,
                date=date,
                location=location,
                category=category,
                organizer=organizer,
                capacity=capacity,
                club=club,
            )
        # update() skips post_save: no "event changed" emails on a re-run
        Event.objects.filter(pk=event.pk).update(
            description=description,
            date=date,
            location=location,
            category=category,
            capacity=capacity,
            club=club,
            reminder_sent_at=None,
        )
        event.refresh_from_db()
        return event

    @staticmethod
    def _register(event: Event, student: User) -> None:
        registration, _ = EventRegistration.objects.get_or_create(event=event, student=student)
        # seeded students don't need a confirmation email; the flag makes the
        # queued confirmation task a no-op
        EventRegistration.objects.filter(pk=registration.pk).update(
            confirmation_sent_at=timezone.now(), deleted_at=None
        )

    # ---- library --------------------------------------------------------------

    def _library(self, users: dict[str, User]) -> None:
        subjects = {subject.name: subject for subject in Subject.objects.all()}
        algebra = subjects["Algebra and Calculus"]
        physics = subjects["Physics"]
        programming = subjects["Python Programming"]

        calculus = self._resource(
            "Calculus I lecture notes",
            "Limits, derivatives and integrals with solved examples.",
            Resource.ResourceType.LECTURE_NOTES,
            algebra,
            users["student"],
            "calculus_notes.pdf",
            self._pdf(pages=3),
            pages=3,
            downloads=42,
        )
        self._resource(
            "Mechanics formula sheet",
            "Kinematics, dynamics, energy and momentum on one page.",
            Resource.ResourceType.STUDY_GUIDE,
            physics,
            users["student2"],
            "mechanics_formulas.pdf",
            self._pdf(pages=1),
            pages=1,
            downloads=17,
        )
        django_guide = self._resource(
            "Django REST cheat sheet",
            "Serializers, ViewSets, routers and permissions in short.",
            Resource.ResourceType.STUDY_GUIDE,
            programming,
            users["tutor"],
            "drf_cheatsheet.txt",
            (
                "Django REST Framework cheat sheet\n"
                "- ModelSerializer: fields from the model\n"
                "- ModelViewSet + DefaultRouter: CRUD URLs for free\n"
                "- permission_classes / has_object_permission: who can do what\n"
            ).encode(),
            downloads=8,
        )
        Bookmark.objects.update_or_create(
            user=users["student"], resource=django_guide, defaults={"deleted_at": None}
        )
        Bookmark.objects.update_or_create(
            user=users["student2"], resource=calculus, defaults={"deleted_at": None}
        )

    @staticmethod
    def _pdf(pages: int) -> bytes:
        writer = PdfWriter()
        for _ in range(pages):
            writer.add_blank_page(width=595, height=842)  # A4
        buffer = BytesIO()
        writer.write(buffer)
        return buffer.getvalue()

    @staticmethod
    def _resource(
        title: str,
        description: str,
        resource_type: str,
        subject: Subject,
        uploader: User,
        filename: str,
        content: bytes,
        *,
        downloads: int,
        pages: int | None = None,
    ) -> Resource:
        resource = Resource.objects.active().filter(title=title, uploader=uploader).first()
        if resource is None:
            resource = Resource(title=title, uploader=uploader)
        resource.description = description
        resource.resource_type = resource_type
        resource.subject = subject
        # write the file only when it's missing, so re-runs don't pile up copies
        if not resource.file or not resource.file.storage.exists(resource.file.name):
            resource.file.save(filename, ContentFile(content), save=False)
        resource.save()
        # file_size set = already checked, so process_uploaded_file skips it
        Resource.objects.filter(pk=resource.pk).update(
            file_size=len(content),
            page_count=pages,
            download_count=downloads,
        )
        return resource
