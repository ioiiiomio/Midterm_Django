# KBTU CampusHub

One campus portal for KBTU students: users, campus events, student clubs, a study library and tutoring.
Midterm was a server-rendered site; for the endterm we are building a REST API (DRF ViewSets) with Redis, Celery and three languages (EN / RU / KK).
Below is how to run it and the rules for the team.

If you change something in the project (new app, new setting, new package) - update this README and CHANGELOG pls.

## What we use
- Python 3.12 (3.9 won't work with Django 5)
- Django 5.2
- Django REST Framework + simplejwt (JWT login) + drf-spectacular (Swagger) + django-filter
- Redis (cache, rate limits, OTP, tokens) and Celery (background and periodic tasks)
- Docker + docker-compose for the full stack (Postgres, Redis, Celery, Mailpit)
- gettext for translations (`makemessages` / `compilemessages`)
- uv for venv and packages - https://github.com/astral-sh/uv
- ruff for linting (config is in `ruff.toml`)
- Pillow (needed for club logos, `ImageField`)

Install uv:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```
Windows:
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Install gettext (for translations):
- macOS: `brew install gettext` (if `which msgfmt` prints nothing: `brew link gettext --force`)
- Windows: https://mlocati.github.io/articles/gettext-iconv-windows.html
- Linux: `sudo apt install gettext`

## How to run

Clone:
```bash
git clone <repo-url>
cd Midterm_Django
```

Create `settings/.env` from the example (needed for both ways below):
```bash
cp settings/.env.example settings/.env
```
It must contain:
```
CAMPUS_ENV_ID=local
CAMPUS_SECRET_KEY=your-secret-key
CAMPUS_ALLOWED_HOSTS=localhost,127.0.0.1
CAMPUS_REDIS_URL=redis://127.0.0.1:6379/0
CAMPUS_CELERY_BROKER_URL=redis://127.0.0.1:6379/1
```
Generate a real key with:
```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```
Don't push `.env` to github!! It's in `.gitignore`.

### Option A: Docker (recommended, same as the defense)

```bash
docker compose up --build
```

| Service | What | URL / port |
|---|---|---|
| web | Django (`runserver`, applies migrations on start) | http://localhost:8000/api/docs/ |
| celery_worker | runs `.delay()` tasks | - |
| celery_beat | runs periodic tasks from `CELERY_BEAT_SCHEDULE` | - |
| postgres | database | localhost:5433 |
| redis | cache (db 0) + Celery broker (db 1) | localhost:6379 |
| mailpit | catches every email the app sends | http://localhost:8025 |

Inside Docker the settings are `settings.env.docker` (Postgres). docker-compose sets its own DB and Redis variables, you don't need to change `.env`.

Useful commands:
```bash
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py test
docker compose logs -f celery_worker
docker compose down          # stop
docker compose down -v       # stop and delete the database
```

### Option B: local venv (SQLite)

Make venv and install packages:
```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements/dev.txt
```
On Windows: `.venv\Scripts\activate`

No uv? `python -m pip install -r requirements/dev.txt` inside the venv works too.

Make sure `python --version` says 3.12. Also pick `.venv` as interpreter in PyCharm.

Redis is still needed (cache, Celery). Start only Redis from docker-compose:
```bash
docker compose up -d redis
```

Then:
```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Celery (optional locally, two more terminals):
```bash
celery -A settings worker -l info
celery -A settings beat -l info
```
Locally emails are printed to the console (runserver / celery worker output), not sent.

Demo data for tutoring (local only):
```bash
python manage.py seed_tutoring
```
It prints demo account emails and their shared password (`--password` to choose another one). You get an admin, three tutors, two students, open / nearly full / cancelled sessions and a finished session with a review.

## API (endterm)

All new endpoints are **DRF ViewSets only**, mounted at `/api/v1/<app>/`.

| URL | What |
|---|---|
| `/api/docs/` | Swagger UI - try every endpoint here |
| `/api/schema/` | OpenAPI schema |
| `/api/v1/users/` | users, auth |
| `/api/v1/events/` | events |
| `/api/v1/clubs/` | clubs |
| `/api/v1/library/` | library |
| `/api/v1/tutoring/` | tutoring |

Auth:

| Method | URL | Body / result |
|---|---|---|
| POST | `/api/v1/users/auth/register/` | email, first_name, last_name, role (student / tutor), preferred_language, password, password_confirm |
| POST | `/api/v1/users/auth/login/` | email, password → `access` (15 min), `refresh` (7 days), user |
| POST | `/api/v1/users/auth/refresh/` | refresh → new access + new refresh |
| GET | `/api/v1/users/me/` | the logged in user (needs token) |

In Swagger: call `auth/login/`, copy `access`, click **Authorize**, paste the token. It stays after a page reload.

Every endpoint needs a login by default (`IsAuthenticated`). To open one, set `permission_classes` on the ViewSet or action.

### Adding your ViewSets

Every app has the same files:

| File | What goes there |
|---|---|
| `serializers.py` | DRF serializers |
| `permissions.py` | your custom permissions (`has_permission` + `has_object_permission`) |
| `views.py` | ViewSets only (no new function views / template views) |
| `api_urls.py` | your router |
| `tasks.py` | Celery tasks |
| `tests.py` | tests |

Register a ViewSet:
```python
# apps/events/api_urls.py
from rest_framework.routers import DefaultRouter

from apps.events.views import EventViewSet


router = DefaultRouter()
router.register("events", EventViewSet, basename="event")

urlpatterns = router.urls
```
Extra endpoints = `@action(detail=True / False, methods=[...])` on the ViewSet.

## Shared building blocks (`apps/abstracts`)

- **Soft delete.** Every `AbstractBaseModel` has `Model.objects.active()`, `.deleted()` and `.soft_delete()`.
  Rows are **not** hidden by default (admin and "restore a cancelled registration" need them), so always call `.active()` in API querysets.
- **`SoftDeleteModelViewSet`** (`apps/abstracts/viewsets.py`): hides deleted rows, `DELETE` calls `soft_delete()`. If you override `get_queryset()`, start from `super().get_queryset()`.
- **`IsAdminRole`** (`apps/abstracts/permissions.py`): role `admin` or superuser. Use it for admin-only writes.
- **Cache helpers** (`apps/abstracts/cache.py`):
  ```python
  from apps.abstracts.cache import get_or_set, invalidate_prefix, make_localized_key, params_part

  key = make_localized_key("events", "list", params_part(request.query_params))
  data = get_or_set(key, lambda: build_list(), 60)   # 60 s - write why next to it
  invalidate_prefix("events:list")                    # after create / update / delete
  ```
  Use `make_localized_key` for responses with translated text, otherwise a Russian user can get a cached English answer.
  Write every key and its TTL (and why) into your app's part of the defense notes.

## Celery

Tasks go into `apps/<app>/tasks.py` with `@shared_task`, they are found automatically.

- pass ids, not objects: `send_confirmation.delay(registration.pk)`
- start them after the data is saved: `transaction.on_commit(lambda: send_confirmation.delay(registration.pk))`
- tasks must be safe to run twice (use a flag like `reminder_sent_at`)
- no dummy tasks - every task needs a business reason (the professor will ask)

Periodic tasks go into `CELERY_BEAT_SCHEDULE` in `settings/base.py`, with a comment saying why that interval:
```python
from celery.schedules import crontab

CELERY_BEAT_SCHEDULE = {
    "events-send-reminders": {
        "task": "apps.events.tasks.send_event_reminders",
        "schedule": crontab(minute="*/15"),  # reminders go out 24 h before start
    },
}
```

## Translations (EN / RU / KK)

Every string a user can see goes through `gettext_lazy` (models, serializers, choices, errors) or `gettext` (inside functions):
```python
from django.utils.translation import gettext_lazy as _

title = CharField(_("title"), max_length=200)
raise ValidationError(_("This event is full."))
```

Each app keeps its own `apps/<app>/locale/`. Update your app:
```bash
cd apps/<your_app>
django-admin makemessages -l ru -l kk
# fill msgstr in locale/ru/LC_MESSAGES/django.po and locale/kk/LC_MESSAGES/django.po
cd ../..
python manage.py compilemessages --ignore ".venv/*"
```
Commit both `.po` and `.mo`. Kazakh is `kk` (Django's code), not `kz`.

In a `.po` file only change the `msgstr ""` lines. Never touch the first `msgid ""` / `msgstr ""` block - it's the file header.

Each user has `preferred_language` (en / ru / kk); the API answers in it (language middleware comes in Sprint 1).

## Pages (midterm, template views)

These still work while we move to the API. Don't add new template pages.

| URL | What |
|---|---|
| `/` | home, cards for every app when logged in |
| `/users/register/` | sign up (student or tutor) |
| `/users/login/` | login with email (there is no username) |
| `/users/profile/` | my profile |
| `/users/profile/edit/` | edit my name |
| `/tutoring/` | tutor directory, search and subject filter |
| `/tutoring/tutors/<id>/` | tutor page, upcoming sessions, reviews, booking |
| `/tutoring/schedule/` | tutor: my sessions (add / edit / cancel) |
| `/tutoring/profile/edit/` | tutor: my tutor profile |
| `/tutoring/bookings/` | student: my bookings, cancel, leave a review |
| `/library/` | study resources list (login required, upload for tutors / admins) |
| `/events/` | campus events, registration |
| `/clubs/` | clubs list, search and category filter |
| `/clubs/<id>/` | club page, members, join requests |
| `/admin/` | admin |

Open the site with **one** host - `localhost:8000` **or** `127.0.0.1:8000`. Cookies don't go between them, so mixing gives CSRF errors.

## Structure
```
apps/
  __init__.py  (needed, without it `manage.py test` finds 0 tests)
  abstracts/   AbstractBaseModel + ActiveQuerySet, SoftDeleteModelViewSet, IsAdminRole, cache helpers
  users/       custom user (preferred_language, is_email_verified), StudentProfile, Notification, JWT auth API
  tutoring/    tutor profiles, shared Subject, sessions, bookings, reviews, seed_tutoring command
  library/     study resources, bookmarks: upload, edit, delete, protected download
  events/      events, registration with capacity check, waitlist (see apps/events/DEFENSE.md)
  clubs/       clubs, memberships with roles, join requests, announcements
  <app>/api_urls.py   API router of the app
  <app>/locale/       RU / KK translations of the app
locale/        project-level translations (language names, templates)
templates/
  base.html    main layout with navbar and messages, extend it in your pages
  home.html    home page with cards for every app
static/
settings/
  .env         your local secrets (not in git)
  .env.example template for .env (in git)
  conf.py      reads .env
  base.py      main settings (DRF, JWT, Swagger, Redis, Celery, email, languages)
  celery.py    Celery app
  urls.py
  env/
    local.py   sqlite, emails in console
    docker.py  postgres in docker-compose
    prod.py    postgres
requirements/
  base.txt
  dev.txt
  prod.txt
Dockerfile
docker-compose.yml
ruff.toml
.gitignore
.gitattributes  (keeps line endings LF for everyone)
```

## Team

| App | Who |
|---|---|
| users | <name> (team lead) |
| events | <name> |
| clubs | <name> |
| library | <name> |
| tutoring | <name> |

Tasks, epics and sprints are in Actarum.

## Apps in short

**Users.** Roles are `student`, `tutor`, `admin`. Students and tutors can register themselves, admins are created in the admin panel. Every user has a preferred language (en / ru / kk) and an email-verified flag. Students have a `StudentProfile` (student ID, faculty, year). `Notification` keeps in-app notifications from all apps. Login through the API with JWT.

**Tutoring.** `tutoring.Subject` is the subject table for the whole project (library uses it too). Tutors fill their tutor profile (headline, subjects, rate, "is available") and add sessions to their schedule. A tutor shows in the directory only when "is available" is on. Students book seats, can cancel before the session starts, and leave a review after it ends. Validation: seat capacity, no overlapping bookings, no overlapping sessions for a tutor, sessions only in the future.

**Library.** Logged in users browse and download resources. Tutors and admins upload; the uploader or an admin can edit / delete. Files are downloaded through a view, not a public `/media/` link. Users can bookmark resources; `download_count` is filled from Redis counters (Sprint 2).

**Events.** Any logged in user can create an event and becomes the organizer. Organizer, admin or superuser can edit / delete. Registration and cancel are POST only, capacity is checked inside a transaction. Rejoining restores the same registration. Registration closes when the event starts. A full event has a waitlist (positions are never reused), the organizer marks attendance, and an event can be hosted by a club. Details: `apps/events/DEFENSE.md`.

**Clubs.** Logged in users create clubs (creator becomes president and member). Others send a join request, the president approves or rejects it. A rejected user can ask again after 7 days; a member who left can ask again right away. Members have roles (president / officer / member). Only the president can edit / delete the club; deleting is a soft delete and frees the name. Clubs have an optional logo (needs Pillow) and announcements for members.

## Connecting your app to the navbar (template pages)

The navbar in `base.html` and the cards on the home page link to every app. A link shows up only when your app has a URL with the right name, so nothing breaks before that.

You need 3 things:

1. `app_name` in your `urls.py` - the same as your app folder name
2. the main (list) page with `name="list"`
3. your urls included in `settings/urls.py`

| App | `app_name` | List URL name |
|---|---|---|
| tutoring | `"tutoring"` | `tutoring:list` |
| library | `"library"` | `library:list` |
| events | `"events"` | `events:list` |
| clubs | `"clubs"` | `clubs:list` |

**Don't rename `list`** - the navbar, home page and other apps use it.
API routers use their own namespaces (`events_api`, `clubs_api`, ...), so they don't clash with these.

## Notes for everyone

Your models should inherit from AbstractBaseModel:
```python
from apps.abstracts.models import AbstractBaseModel


class Event(AbstractBaseModel): ...
```

If you need a link to user use `settings.AUTH_USER_MODEL`, not User directly:
```python
from django.conf import settings

organizer = ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=CASCADE)
```

User roles: check like `user.role == User.Role.TUTOR` in python.

Subjects are shared: `from apps.tutoring.models import Subject`. Don't make another Subject model.

`soft_delete()` doesn't really delete, it just sets `deleted_at`. Show only `Model.objects.active()`. `deleted_at` is not editable in forms and admin - only `soft_delete()` sets it. If something "disappeared", check its `deleted_at` in the shell.

When a user changes his own stuff, take the object from `request.user` (filter the queryset by owner) or check it in `has_object_permission`, not only from the url id, so nobody can edit other people's things.

The owner / author / organizer is always set from `request.user` in `perform_create()`, never from the request body.

## Git workflow

- `main` is protected: nobody commits to it directly. Make your branch from the latest `main`, open a PR into `main`, one teammate approves it.
- Before every commit run `git status -sb` - the first line shows your branch. If it says `## main`, stop and `git switch -c <your-branch>`.
- PRs are merged with **Squash and merge** - one clean commit per PR.
- Keep PRs small (one feature or fix), merge often.
- To get the latest `main` into your branch use **merge, not rebase**:
  ```bash
  git fetch origin
  git merge origin/main
  ```
  Rebasing a branch you already pushed creates duplicate commits and the same conflicts again and again.
- Never `--amend` or force-push a commit that is already on GitHub.
- Optional, but helps: `git config --global rerere.enabled true` - git remembers how you solved a conflict.
- Don't commit `.env`, `db.sqlite3`, `media/`, `.idea/`, `logs/` - they are in `.gitignore`.

## Before PR
```bash
ruff check .                                         # read it first, then --fix if it's only formatting
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test                                # start Redis first, or 2 cache tests are skipped
```
Changed translatable strings? `makemessages` + fill + `compilemessages`, commit `.po` and `.mo`.

## If something breaks
- `TemplateDoesNotExist` - check file name and folder: `apps/<app>/templates/<app>/file.html` (`.html`, not `.htm`)
- `NoReverseMatch` - forgot the namespace (`users:login`, not `login`), app not included in `settings/urls.py`, `app_name` missing, or someone renamed a url (`grep -rn "old_name" templates/ apps/`)
- `CAMPUS_ENV_ID not found` - `settings/.env` is missing (git can delete it when switching branches) - copy it again from `.env.example`
- `Cannot use ImageField because Pillow is not installed` / `No module named 'celery'` / `'rest_framework'` - `uv pip install -r requirements/dev.txt`
- `Error 111 connecting to 127.0.0.1:6379. Connection refused` - Redis is not running: `docker compose up -d redis`
- `401 Authentication credentials were not provided` - no `Authorization: Bearer <access>` header, or the access token expired (15 min) - log in again or call `auth/refresh/`
- `Can't find msgfmt` - gettext is not installed (see "What we use")
- `duplicate message definition` in `compilemessages` - a translation was written into the `.po` header (`msgid ""`); regenerate the file with `makemessages`
- translation doesn't show - forgot `compilemessages`, the entry is marked `#, fuzzy` (delete that line), or `msgstr` is empty
- ruff `F401 imported but unused` - something is missing (e.g. a settings block not pasted yet), don't let `--fix` delete the import blindly
- `Model ... was already registered` - the same model class is written twice in `models.py` (usually after a merge conflict)
- `CSRF verification failed` - form has no `{% csrf_token %}`, or you mixed `localhost` and `127.0.0.1`, or the page is old - reload and try again
- `You have N unapplied migration(s)` - run `python manage.py migrate`
- `manage.py test` runs 0 tests or crashes with `TypeError ... NoneType` - `apps/__init__.py` is missing
- object exists in admin but not on the site / API - check `deleted_at`, `is_available` / `is_cancelled`, and that its date is in the future
- left over `<<<<<<<` / `>>>>>>>` - `grep -rn "<<<<<<<\|>>>>>>>" apps/ templates/ settings/`
- weird old error after you fixed it - stop runserver (Ctrl+C) and start again (Celery worker too)
- `'tuple' object has no attribute ...` - extra comma at the end of a line like `model = User,`
- `No module named 'django'` - venv is not activated

## Rules
- work only in your app; shared files (`base.html`, `home.html`, `settings/`, `abstracts`, `docker-compose.yml`) - tell the team lead
- new endpoints only as ViewSets; every custom permission has `has_permission` and `has_object_permission`
- every user-facing string through `_()`, translated in RU and KK
- make migrations only for your app, and `git pull` / `git merge origin/main` before `makemigrations`
- type hints + PEP8
- run ruff from the project root, not from inside your app folder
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
This PR targets sprint1/events-viewsets-permissions, which already contains merged Sprint 2 (#25). No shared CI or platform files are changed. The app-owned Events Sprint 3 workflow checks all Events tests on PostgreSQL and Redis.

Sprint 3 validation: 288 repository tests passed on Docker/Python 3.12 with PostgreSQL
and Redis, no skips (150.391s). In Docker: `ruff check .`, `python manage.py check`,
`python manage.py makemigrations --check --dry-run` and `python manage.py test` passed.
GNU `msgfmt --check --check-format` validated all three Events catalogs, and Django
`compilemessages` rebuilt EN/RU/KK .mo files. API and email tests verify their content.
Existing email templates from Sprint 2 are reused and verified rather than rewritten.
All 32 original scenarios have API equivalents; frozen legacy tests remain enabled.
Shared helpers are dependencies of the base branch; no other app or shared CI file is modified.
.github/workflows/events-sprint3.yml is owned by Events and implements the task 2.7 CI criterion.
