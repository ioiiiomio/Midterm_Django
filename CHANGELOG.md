# CHANGELOG

## 1.13.0 - 30.11.2026 - Sprint 0: app models
### Added
- tutoring: `TutoringSession.reminder_sent_at`, `Booking.review_requested_at` (one reminder / one review request per booking)
- library: `Resource.download_count`, new `Bookmark` model (one per user and resource)
- clubs: `Membership.role` (president / officer / member), statuses `expired` and `left`, new `ClubAnnouncement` model
- clubs: tests (the app had none)
- events: `EventWaitlistEntry` (position never reused), `EventRegistration.attended`, `Event.reminder_sent_at`, optional `Event.club` (hosting club, admin only for now)
- `Upload resource` link on the library list for tutors and admins

### Changed
- `tutoring.Subject` is the one shared subject table; library resources point to it (data migration matches subjects by name, case-insensitive, and creates missing ones)
- library: only tutors and admins upload; admins can edit / delete any resource; list and detail need login
- clubs: `Club` and `Membership` inherit `AbstractBaseModel`; deleting a club is a soft delete and frees its name
- clubs: choices are `TextChoices`; `unique_together` -> `UniqueConstraint`
- clubs: a rejected user can apply again after 7 days, a member who left or an expired request right away
- clubs: approve / reject only works on pending requests
- clubs: data migration gives every president an approved membership with the president role

### Removed
- `library.Subject` (moved to the shared `tutoring.Subject`)
- unused `apps/library/mixins.py` and `apps/library/templates/library/base.html` (shadowed by the main `base.html`)

## 1.12.0 - 30.11.2026 - Sprint 0: lead setup
### Added
- docker-compose: web, postgres, redis, celery worker, celery beat, mailpit; `Dockerfile`, `.dockerignore`, `settings/env/docker.py`
- Redis cache (django-redis, db 0) and shared helpers in `apps/abstracts/cache.py` (`make_key`, `make_localized_key`, `params_part`, `get_or_set`, `invalidate_prefix`)
- Celery (`settings/celery.py`): Redis broker (db 1), Asia/Almaty timezone, `CELERY_BEAT_SCHEDULE` in settings
- email settings: console backend locally, Mailpit in Docker
- `ActiveQuerySet` on every `AbstractBaseModel`: `.active()`, `.deleted()`, `.soft_delete()`
- `SoftDeleteModelViewSet` (hides deleted rows, `DELETE` = soft delete) and `IsAdminRole` permission in `apps/abstracts`
- users: `preferred_language` (en / ru / kk) and `is_email_verified` on `User`
- users: new models `StudentProfile` (student ID, faculty, year of study) and `Notification`
- users API: `auth/register/`, `auth/login/`, `auth/refresh/` (JWT) and `me/`
- RU and KK translations for users and abstracts
- tests for users and abstracts (98 tests in total)

### Changed
- existing users are marked as email-verified by a data migration, so nobody gets locked out when verification is enforced
- superusers are created as email-verified
- `.env.example`: Redis URLs for running outside Docker

## 1.11.0 - 30.11.2026 - Sprint 0: translations
### Added
- translations base: English (default), Russian, Kazakh (`kk`, not `kz`); `LANGUAGES`, `LOCALE_PATHS`
- per-app `locale/` folders; root `locale/` for settings and templates
- role labels translated (student, tutor, admin)

### Changed
- `LANGUAGE_CODE` is `en` (was `en-us`)

## 1.10.0 - 30.11.2026 - Sprint 0: DRF skeleton
### Added
- Django REST Framework with JWT auth (simplejwt): access token 15 min, refresh token 7 days, rotation
- Swagger docs at `/api/docs/`, schema at `/api/schema/` (drf-spectacular)
- django-filter, search and ordering as default filter backends; page size 20
- API router per app (`apps/<app>/api_urls.py`), mounted at `/api/v1/<app>/`

### Changed
- every API endpoint requires login by default (`IsAuthenticated`)

## 1.9.0 - 30.11.2026 - Sprint 0: repo cleanup
### Fixed
- `apps/__init__.py` was missing on main, so `manage.py test` found 0 tests (now 64)
- missing migrations for `deleted_at` (`editable=False`) in events, library, tutoring
- fresh install crashed: Pillow and django-bootstrap5 added to `requirements/base.txt`
- `settings/env/prod.py` imported the empty `settings.env` package instead of `settings.base`; DB host and port were literal strings
- `.gitignore` rule `env/` also ignored `settings/env/`, now `/env/`
- `staticfiles.W004` warning: added `static/` folder
- `LOGOUT_REDIRECT_URL` goes home, as the README says

### Removed
- `.idea/`, `logs/`, `media/` and the `requirements.txt` freeze from git (they stay on disk, ignored)

## 1.8.0 - 16.10.2026
Integration of all apps after merging events, clubs, library and tutoring.

### Added
- clubs templates: list (search + category filter), detail (members, join request, pending requests for the president), create / edit form with logo upload, delete confirm
- tutoring templates wired to the views: tutor list, tutor detail with booking, tutor profile, my schedule, session form, my bookings, review form
- `apps/__init__.py` so `manage.py test` can discover tests
- `.gitignore` (venv, `.env`, sqlite, media, caches, IDE, OS files) and `.gitattributes` (LF line endings)
- `settings/.env.example`
- Pillow in requirements (club logos)
- README: pages table, apps overview, git workflow, more troubleshooting

### Changed
- list urls follow the navbar rule: `tutoring:tutor_list` -> `tutoring:list`, `library:resource_list` -> `library:list`
- clubs urls are namespaced (`clubs:list`, `clubs:detail`, `clubs:create`, `clubs:edit`, `clubs:delete`, `clubs:join`, `clubs:manage_request`), join and approve / reject are POST only
- library pages extend the main `base.html` (navbar and messages on every library page)
- `AbstractBaseModel.deleted_at` is `editable=False` - only `soft_delete()` can set it
- `soft_delete()` also saves `updated_at`
- git flow: branch from `main`, merge (not rebase) to update, squash merge PRs

### Fixed
- duplicate `Membership` model in clubs after merge conflict (broke admin and `unique_together`)
- duplicated half of clubs `views.py` left after rebase
- `NoReverseMatch` for `tutor_list` on home, tutoring and library pages
- tutoring session hidden because `deleted_at` was filled in the admin form
- `{% url 'login' %}` on home page -> `users:login`
- ruff: import order, trailing newlines, `__str__` return types in clubs

## 1.7.0 - 15.10.2026 - Events
### Added
- Event and EventRegistration models using the shared user and abstract base model
- database constraints, initial events migration, admin list / search / filters
- event list / detail / create / edit / delete pages at `/events/`, `events:list` for the navbar
- local-date and category filters, organizer / admin permissions, CSRF-protected registration
- capacity check with transactional locking, soft cancel and rejoin
- events tests and `apps/events/DEFENSE.md` demo guide

## 1.6.0 - 15.10.2026 - Tutoring, Library, Clubs
### Added
- tutoring: tutor profiles, subjects, schedule sessions, student bookings and reviews
- tutoring: tutor directory with subject filter and text search
- tutoring: role-checked tutor schedule and student booking flows
- tutoring: capacity, duplicate booking, schedule conflict and review eligibility validation
- tutoring: admin, templates, tests, initial migration
- tutoring: repeatable `seed_tutoring` command with local demo accounts
- library: resources with subject and type, upload / detail / edit / delete
- library: role-based access, owner or admin edit / delete, protected downloads
- clubs: Club and Membership models, admin
- clubs: create, edit, delete (president only), join requests, approve / reject

## 1.5.0 - 15.10.2026
### Added
- navbar links to tutoring, library, events and clubs (shown only when the app has a `<app>:list` url)
- home page cards for tutoring, library, events and clubs for logged in users
- login / sign up links in navbar and on home page for guests
- README section "Connecting your app to the navbar" with url naming rules

### Changed
- login and logout urls are namespaced: `users:login`, `users:logout`
- logout redirects to home page, no logout template

### Fixed
- `NoReverseMatch` for `logout` and `login` in base.html and home.html
- missing `auth_views` import in users urls (now uses `LogoutView` directly)

## 1.4.0 - 15.10.2026
### Added
- profile page (`/users/profile/`) - shows name, email, role and join date
- profile edit page (`/users/profile/edit/`) - user can change first and last name only
- ProfileForm
- messages block in base.html
- link to profile in navbar
 - library app: role-based access (student/tutor/admin), owner-only edit/delete, protected downloads

### Fixed
- base.html had wrong extension (.htm)
- imports and blank lines in users views and forms (ruff)

## 1.3.0 - 15.10.2026
### Added
- register, login and logout pages in users app
- RegisterForm (student or tutor only, admin can't register by himself)
- base.html with navbar and home page
- LOGIN_URL, LOGIN_REDIRECT_URL, LOGOUT_REDIRECT_URL in settings
- MEDIA_URL and MEDIA_ROOT
- ruff.toml with our lint rules

### Changed
- TIME_ZONE is now Asia/Almaty
- DATABASES moved from base.py to env files only

### Fixed
- trailing comma bugs in settings and forms
- removed sys.path hack from settings

## 1.2.0 - 15.10.2026
### Added
- abstracts app with AbstractBaseModel (created_at, updated_at, deleted_at, soft_delete)
- custom User in users app - email login and roles
- AUTH_USER_MODEL in settings
- empty apps: events, clubs, library, tutoring
- split settings into conf / base / env (local, prod)

### Changed
- moved to python 3.12
- updated README

### Fixed
- removed extra git repo inside settings/env
- fixed BASE_DIR and db path

### Removed
- education and auths apps (same as tutoring and users)

## 1.1.0 - 15.10.2026
### Added
- README and CHANGELOG
- project structure from HW1
- ruff linting
## Events Sprint 1 (2.2, 2.3)

Events API: `/api/v1/events/events/`, `registrations/`, `waitlist/`; Swagger: `/api/docs/`.
CRUD, date/category filters, register/cancel/rejoin, full-event waitlist, participants,
upcoming (7 days), own registrations and organized events. Check-in requires the
organizer/admin and an event that has started. Registration is student-only;
organizers may cancel participant registrations. HTML routes remain frozen for compatibility.
Sprint 0 Events models are already merged. Parent-row locks and service rules are preserved.

Correction: PR #18 was merged as 46ad929. Its own changes are reverted in this branch,
without rewriting main or removing teammates' later commits. Original work is preserved
in backup/tutoring-sprint1-4548f38. Review the revert before merging this PR.

## Events Sprint 2 (2.4, 2.5)

Redis keys use shared Django campus prefix: events:list:<host/path>:<params>:lang=<lang>
and events:spots:<id>; both TTL 60 seconds. Changes invalidate events:* on commit.
Shared rate_limit: register/cancel_registration/join_waitlist 5/m per user;
create/update/PATCH 10/m per user. Cancellation queues FIFO promotion under the event lock.
Celery tasks accept IDs, dispatch on commit, and reminders run every 15 minutes for
events within 24 hours. Registration delivery timestamps guard confirmation/reminder retries.

Sprint 2 PR targets sprint1/events-viewsets-permissions until Sprint 1 is merged.

## Shared notifications and language (0.9, 0.10)

UserLanguageMiddleware selects query lang > JWT/session preferred language (Redis 24h) >
Accept-Language > en, accepts kz as kk, restores translation context and sets Content-Language.
notify(user_id, kind, context) renders templates/emails/<kind>.txt in the recipient language,
creates Notification and durable NotificationDelivery, and queues email on commit. Templates
use first line as subject. Pass app and a recipient-specific _dedup_key for retry safety.
The outbox retries SMTP errors, skips completed delivery IDs and recovers pending rows every
minute. SMTP cannot provide atomic exactly-once delivery across a crash after server acceptance
and before DB commit; stable Message-ID supports reconciliation of this rare ambiguous case.
Merge this platform PR before Events Sprint 1 and Sprint 2. No existing app helper is replaced.

## Events completed integration

Sprint 2 uses the shared notifications helper directly. Confirmation, event change,
reminder and FIFO promotion create localized in-app notifications and queued emails.
Per-recipient business keys persist across Celery retries; completed recipients are skipped
when a broadcast resumes. The durable outbox retries only outstanding email deliveries.
Review/merge order: platform notifications-language PR, Events Sprint 1 (#24), Events Sprint 2 (#25).

### Verified Events delivery pipeline

Real PostgreSQL + Redis + Celery solo worker + Mailpit: 13 in-app notifications and
13 SMTP emails across EN/RU/KK; cancellation promoted the first waitlisted student;
repeated producers/deliveries added zero duplicates. Beat dispatch and worker execution
were observed with a temporary 5-second smoke interval; production intervals were
separately asserted as 900 seconds for Events and 60 seconds for outbox recovery.
The temporary smoke settings are outside the repository. Production Beat was restored.

Reproduce in an isolated database with migrated schema, worker and Mailpit running:
set CAMPUS_VERIFY_EVENTS=1, DJANGO_SETTINGS_MODULE, database/broker/email settings,
and VERIFY_MAILPIT_URL as appropriate, then run `python scripts/verify_events_pipeline.py`.
This creates verification fixtures; never run it against a production database.

Final validation: Docker/Python 3.12 + PostgreSQL + Redis: 238 tests passed, no skips
(431.938s). `ruff check .`, `makemigrations --check` and Django check passed.
Swagger generated with zero errors; two pre-existing Library warnings remain.
Shared dependencies are reviewable in PR #26; Events PRs remain #24 and #25.
CI validates the dependency stack (#26 -> #24 -> #25). The existing Tutoring
translation test now selects request language explicitly with ?lang=, matching middleware 0.9.

## Events Sprint 3 (2.6, 2.7)

Completed EN/RU/KK model labels, category labels, serializer/filter/permission errors
and the four localized email templates. Added a metadata-only verbose-name migration.
The 32 Midterm scenarios now have API equivalents, including concurrent last-seat
registration; frozen HTML tests remain as compatibility regressions. Additional tests
cover every action's authentication, ownership, check-in cutoff/cancellation races,
waitlist rejoin/FIFO, reminder windows, translations and email/in-app content.
See apps/events/TEST_COVERAGE.md for the scenario-by-scenario mapping.

Check-in re-reads the active registration after acquiring the parent lock. Invalid
category/date filters return localized 400 errors. SQLite lock contention returns the
existing localized busy message; PostgreSQL row-lock behavior is retained.
Sprint 3 is based on the branch containing merged Sprint 1 and Sprint 2; the diff is limited to Events, its documentation and its dedicated test workflow.

Sprint 3 validation: 288 repository tests passed on Docker/Python 3.12 with PostgreSQL
and Redis, no skips (150.391s). In Docker: `ruff check .`, `python manage.py check`,
`python manage.py makemigrations --check --dry-run` and `python manage.py test` passed.
GNU `msgfmt --check --check-format` validated all three Events catalogs, and Django
`compilemessages` rebuilt EN/RU/KK .mo files. API and email tests verify their content.
Existing email templates from Sprint 2 are reused and verified rather than rewritten.
All 32 original scenarios have API equivalents; frozen legacy tests remain enabled.
Shared helpers are dependencies of the base branch; no other app or shared CI file is modified.
Added the app-owned Events Sprint 3 workflow for the task 2.7 CI criterion.
