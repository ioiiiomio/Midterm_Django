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
- django-unfold for the look of `/admin/`
- Docker + docker-compose for the full stack (Postgres, Redis, Celery, Mailpit)
- gettext for translations (`makemessages` / `compilemessages`)
- uv for venv and packages - https://github.com/astral-sh/uv
- ruff for linting (config is in `ruff.toml`). `ANN401` is on: no `Any` in annotations. Apps that still have `Any` are listed under `per-file-ignores`; delete your app's line when you clean it (Epic 3)
- Pillow (needed for club logos, `ImageField`)

There are no HTML pages: `/` redirects to Swagger (`/api/docs/`), and `/admin/` is the only server-rendered UI.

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

Is Celery alive? Beat runs `abstracts.ping` every 10 min, it writes the time to Redis:
```bash
docker compose exec web python manage.py shell -c "from django.core.cache import cache; print(cache.get('abstracts:ping:last'))"
```
`None` for more than 30 min = beat or the worker is down.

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

Demo data for every app (local / defense only):
```bash
python manage.py seed_demo            # safe to run again, nothing is duplicated
python manage.py seed_demo --flush    # empty the database first
docker compose exec web python manage.py seed_demo
```
Every model of every app gets rows: users in all roles with verified emails (one student per language: en / ru / kk), student profiles, notifications, tutors with sessions, bookings and a review, clubs with a pending request and announcements, a full event with a waitlist and one already started, library resources with real files and bookmarks. It prints the demo accounts and their shared password (`--password` to choose another one). `seed_tutoring` alone still works for tutoring only.

## API (endterm)

Swagger: http://localhost:8000/api/docs/ (press **Authorize**, paste the `access` token from login).

### Error format (every app)

Every error answer has the same shape (`apps/abstracts/exceptions.py`):
```json
{"detail": "Only administrators can do this.", "code": "permission_denied"}
```
400 validation errors add the messages per field under `errors`. With one problem `detail` is that message, with several it's "Some fields are not valid.":
```json
{"detail": "A user with this email already exists.", "code": "invalid", "errors": {"email": ["A user with this email already exists."]}}
```
`Model.full_clean()` errors raised in a view become this 400 too (not a 500). In tests check fields with `response.data["errors"]["email"]` and codes with `response.data["code"]`.

### Pagination (every list)

`apps/abstracts/pagination.py` -> `CampusPagination`, set as the default for every ViewSet:
```json
{"count": 45, "total_pages": 3, "current_page": 1, "page_size": 20, "next": "...?page=2", "previous": null, "results": [...]}
```
`?page=2` picks the page, `?page_size=50` the size (max 100, more is capped). If you cache a list response, put the whole query string in the key, `page_size` included.

### Language of the answer

`UserLanguageMiddleware` (`apps/abstracts/middleware.py`) picks one language per request, first match wins:

1. `?lang=ru` (`kz` works too, it means `kk`) - use it in Swagger demos
2. the logged-in user's `preferred_language` - read from Redis `users:lang:<id>` (24 h), DB only on a miss
3. `Accept-Language` header
4. `en`

The middleware decodes the Bearer token itself: DRF authenticates JWT inside the view, after middleware, so `request.user` is still anonymous there. Every response has a `Content-Language` header.
Before login (login, verify-otp, password reset) only 1, 3 and 4 apply - using the account's language there would tell a stranger that the email is registered. `register` answers in the `preferred_language` sent in its own body.

In tests: send `?lang=ru` or `HTTP_ACCEPT_LANGUAGE="ru"`; `translation.override()` around `self.client` no longer works (the middleware picks the language per request).

### Users (EPIC 1)

Base URL `/api/v1/users/`.

| Endpoint | Who | Rate limit | What |
|---|---|---|---|
| `POST auth/register/` | anyone | ip 5/m | student or tutor account, emails a 6-digit code |
| `POST auth/verify-otp/` | anyone | ip 5/m | confirms the email; sends a welcome notification |
| `POST auth/resend-otp/` | anyone | ip 3/m + 60 s per email | new code; same answer for unknown emails |
| `POST auth/login/` | anyone | ip 10/m | `access` + `refresh` + user (role, language); unverified -> 403 |
| `POST auth/refresh/` | anyone | - | new pair (rotation); old and logged-out tokens are rejected |
| `POST auth/logout/` | anyone | - | blacklists the refresh token and the Bearer access token in Redis |
| `POST auth/password-reset-request/` | anyone | ip 3/m | emails a one-time token (15 min) |
| `POST auth/password-reset-confirm/` | anyone | ip 5/m | token + new password twice |
| `GET/PATCH me/` | logged in | - | own account with the nested profile and counts; PATCH changes the name and language only |
| `POST set-language/` | logged in | - | `en` / `ru` / `kk`; clears the Redis language key |
| `POST change-password/` | logged in | user 5/m | old password required |
| `POST deactivate/` | logged in | user 5/m | closes own account (password to confirm) |
| `GET/POST/PUT/PATCH/DELETE /` , `/<id>/` | admin (`GET /<id>/`: also yourself) | - | all users; `?role=`, `?preferred_language=`, `?is_email_verified=`, `?is_active=`, `?joined_from=` / `?joined_to=` (YYYY-MM-DD); DELETE = soft delete + deactivate |
| `student-profiles/` | student: own, admin: all | - | CRUD; `?faculty=`, `?year_of_study=` |
| `notifications/` | owner | - | list (`?unread=true` / `false`, `?kind=events`), retrieve, delete; `mark-read`, `mark-all-read`, `unread-count` |

Every list also takes `?search=`, `?ordering=`, `?created_after=` and `?created_before=` (filters: `apps/users/filters.py`).

Serializers (GET and POST never share one):

| Model | List | Detail (also the answer to a write) | Create | Update |
|---|---|---|---|---|
| User | `UserListSerializer` | `UserDetailSerializer` | `AdminUserCreateSerializer` | `AdminUserUpdateSerializer`, own account: `MeUpdateSerializer` |
| StudentProfile | `StudentProfileListSerializer` | `StudentProfileDetailSerializer` | `StudentProfileCreateSerializer` | `StudentProfileUpdateSerializer` |
| Notification | `NotificationSerializer` | `NotificationSerializer` | - (created by `notify()`) | - |

A user's detail nests `student_profile` (`null` when there is none or it was deleted) and has `clubs_count` (approved memberships), `registrations_count` (not cancelled) and `unread_notifications`. On top of the JWT user lookup it takes 2 queries, however many clubs, events and notifications the user has: one for the user with the three counts as subqueries (`count_related`), one `Prefetch` for the profile. Three plain `Count()`s in one query would multiply each other's rows (2 clubs x 2 events x 3 notifications = 12 for every count). Student profiles nest `user` with `select_related`.

Celery tasks (`apps/users/tasks.py`):

| Task | When | Why |
|---|---|---|
| `send_otp_email(user_id)` | register, resend-otp | email takes 1-3 s and can fail; retried 3 times on SMTP errors |
| `send_password_reset_email(user_id, token)` | password-reset-request | same |
| `send_welcome_notification(user_id)` | email confirmed | first in-app notification, via `notify()` |
| `purge_unverified_users` | daily 03:00 | accounts unconfirmed for 72 h are deleted: bots can't park fake accounts, a mistyped email can register again. Never deletes staff or anyone who has logged in |
| `purge_old_read_notifications` | weekly, Sunday 04:00 | read notifications older than 90 days are history; unread are kept |

### Events (EPIC 2.2–2.7)

The events API is registered at `/api/v1/events/`:

| Resource | Endpoints and actions |
|---|---|
| `events/` | CRUD (`SoftDeleteModelViewSet`, organizer = `request.user`); filters `date`, `date_from`, `date_to`, `category`, `organizer`, `club`, `has_spots`; `<id>/register/`, `<id>/cancel_registration/`, `<id>/join_waitlist/` (POST); `<id>/participants/` (organizer / admin), `upcoming/`, `my_registrations/`, `organized/` (GET) |
| `registrations/` | list (`?event=`, `?attended=`), retrieve, destroy (= cancel); `<id>/check_in/` (POST, organizer, only after the event started) |
| `waitlist/` | list own entries (`?event=`), destroy (leave the waitlist) |

Paginated lists also take `?search=`, `?ordering=` (events: `date`, `title`, `capacity`, `registrations_count`, `created_at`), `?created_after=` and `?created_before=`; `upcoming/` and `organized/` take the same filters as the event list (`apps/events/filters.py`).

Serializers: `EventListSerializer` / `EventDetailSerializer` for reading (the detail one also answers create and update), `EventCreateSerializer` and `EventUpdateSerializer` for the bodies. Registrations and waitlist entries are read only, they are created by the actions.

`organizer`, `club`, and the `event` / `student` of a registration are nested objects (`select_related`). `available_spots`, `registrations_count` and, in the detail, `waitlist_count` and `is_registered` are subqueries in the same SELECT (`count_related` in `apps/abstracts/querysets.py`, `Exists`), so a page of 20 events costs the same queries as a page of 1. The list is cached for all users together, that's why `is_registered` is only in the detail.

`register` on a full event answers 400 with `"waitlist_available": true`, so the client can offer `join_waitlist`.

**Redis keys, TTLs, and rate limits:**

| Key / Decorator | TTL / Rate | Why |
|---|---|---|
| `events:list:<url>:<params>:lang=<lang>` | 60 s | most-read page, changes rarely; cleared by `invalidate_events()` on any event / registration / waitlist change |
| `@rate_limit("user", "5/m")` on `register`, `cancel_registration`, `join_waitlist` | 5 req / min | each call locks the event row |
| `@rate_limit("user", "10/m")` on create / update | 10 req / min | caps event spam per organizer |

**Celery tasks (`apps/events/tasks.py`)**, all through `notify()`, templates in `apps/events/templates/emails/events/`:
- `send_registration_confirmation(registration_id)`: after `register`; `confirmation_sent_at` makes a second run a no-op.
- `notify_participants_event_changed(event_id, change)`: organizer changed date / location or deleted the event; fans out one `send_event_notification` per participant, so an SMTP retry resends only that one email.
- `promote_from_waitlist(event_id)`: after a cancellation the first waitlisted student is registered with the same `register_student` lock and notified (`notify_waitlist_promotion`).
- `send_event_reminders()`: every 15 min, events starting in the next 24 h; `reminder_sent_at` is set in the same transaction that queues the emails, so running it twice reminds once.

Tests: `python manage.py test apps.events`.

### Tutoring (Final rubric: E0-11, E1-05, E2-05, E3-09/10, E4-09)

The tutoring API is registered at `/api/v1/tutoring/`:

| Resource | Endpoints and actions |
|---|---|
| `tutors/` | CRUD; `?subject=<id>&q=<text>&is_available=<bool>&min_rating=<number>`; `me/` (GET, PATCH); `<id>/reviews/`, `<id>/available_sessions/`, `<id>/stats/` (GET) |
| `sessions/` | CRUD; filters `subject`, `starts_from`, `starts_to`, `has_spots`; `<id>/book/`, `<id>/cancel/` (POST); `<id>/students/`, `my_schedule/` (GET) |
| `bookings/` | list, retrieve, create; filters `status`, `subject`, `starts_from`, `starts_to`; `<id>/cancel/` (POST), `my_bookings/` (GET) |
| `reviews/` | CRUD; filters `tutor`, `rating`, `created_from`, `created_to`; a confirmed completed booking is required; only the author edits within 7 days or deletes |

All endpoints require a JWT. Tutors manage only their own profiles and sessions. Students
see only their own bookings; the session's tutor can see its confirmed bookings through
`students/`. The directory shows available tutors. Reviews and session information can be
read by authenticated users. Ownership and task flags are read-only request fields.

Each list, detail, create, and update action has its own serializer. Tutor and session
lists return nested subjects/tutors with precomputed ratings and seat counts; booking
lists return the session, tutor, and subject together. QuerySets use annotations,
`select_related`, and `Prefetch` so nested output does not query once per row.
The directory filters are declared in `apps/tutoring/filters.py`; search and ordering
are enabled on the list endpoints.

Booking creation and `sessions/<id>/book/` share a transaction that locks the student and
session, calls `full_clean()`, and restores an existing cancelled booking instead of creating
a duplicate. Cancellation is allowed only before the start. Session cancellation or deletion
cancels confirmed bookings. DELETE on profiles, sessions and reviews uses soft deletion.
The API hides deleted rows and deleted related records; validation ignores deleted bookings.

`tutoring.Subject` is shared with Library. Migration `0004` documents every tutoring
model field, adds stable ordering, database constraints, and indexes for tutor availability,
session schedules, bookings, and ratings. The admin has model fieldsets, read-only booking
inline on sessions, soft-delete/restore actions, and a future-session cancellation action.

Tutoring validation and permission messages have EN, RU and KK `.po` / `.mo` catalogs.
Automatic selection of a JWT user's language depends on the team lead's task 0.9.
The tutor directory page is cached whole for 5 minutes (key: host + every query param), and
average ratings are cached per tutor for 5 minutes.
Every session shows `booked_count` and `spots_left` (one COUNT in the list query). `meeting_url`
is `null` except for the session's tutor, admins and students with a confirmed booking. Profile/subject changes invalidate the directory; review changes
invalidate the tutor rating. Redis rate limits are 5 requests/minute for both booking paths
and booking cancellation, and 3 requests/minute for review creation.

Celery sends booking confirmations to both the student and tutor, cancellation notices
to affected students, reminders for sessions starting within one hour (every 10 minutes),
and review requests for completed sessions (hourly). Emails and in-app notifications use
each user's preferred language. Run the Celery worker and beat process for delivery;
locally, emails use the configured console backend.

Tests: `python manage.py test apps.tutoring`. Real concurrency tests run on PostgreSQL;
SQLite skips them because it does not support `select_for_update`. Run the full suite with
PostgreSQL and Redis to exercise concurrency and shared cache/rate-limit tests. Query-budget
tests compare list and detail endpoints with one and twenty related rows.
Demo data is created for every tutoring model by `seed_demo`; see the walkthrough in
[docs/tutoring/DEFENSE.md](docs/tutoring/DEFENSE.md).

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

### Clubs Sprint 1 & 2 (EPIC 3.2 – 3.5)

The clubs API is registered at `/api/v1/clubs/` (so the club list is `/api/v1/clubs/clubs/`; each ViewSet has its own prefix, otherwise the club `<id>/` route would swallow `memberships/` and `announcements/`):

| Resource | Endpoints and actions |
|---|---|
| `clubs/` | CRUD (`SoftDeleteModelViewSet`); `?q=<text>&category=<cat>`; `<id>/join/`, `<id>/leave/`, `<id>/transfer_presidency/` (POST); `<id>/members/`, `<id>/pending_requests/`, `my_clubs/` (GET) |
| `memberships/` | list, retrieve, destroy (kick, president/admin only); `<id>/approve/`, `<id>/reject/`, `<id>/change_role/` (POST) |
| `announcements/` | CRUD (`SoftDeleteModelViewSet`), filtered by `?club=<id>`; only approved members read, only officers/president/admin post |

**Redis keys, TTLs, and rate limits:**

| Key / Decorator | TTL / Rate | Why |
|---|---|---|
| `clubs:list:<url>:<all query params>` | 300 s (5 min) | Caches club directory responses (every filter, page, `page_size` and `ordering` is in the key, plus the host, because `next` / `previous` are absolute URLs); invalidated via `invalidate_prefix("clubs:list")` on club create, update, delete, membership changes, or presidency transfer |
| `@rate_limit("user", "5/m")` on `join` & `leave` | 5 req / min | Prevents join/leave spam against a club president |
| `@rate_limit("user", "10/m")` on `clubs` create & `announcements` create | 10 req / min | Caps club creation and announcement broadcasts per user |

**Celery tasks (`apps/clubs/tasks.py`):**
- every notification is an in-app row plus a per-recipient `send_club_email` task, so an SMTP retry never re-notifies the other members.
- `notify_president_new_request(membership_id)`: notifies the club president when a student submits or re-submits a join request.
- `notify_applicant_decision(membership_id)`: notifies the applicant when their join request is approved or rejected.
- `broadcast_announcement(announcement_id)`: notifies all approved members when a new announcement is posted.
- `expire_stale_join_requests()`: daily periodic task (`CELERY_BEAT_SCHEDULE`, 03:30 Asia/Almaty) that marks `PENDING` requests older than 14 days as `EXPIRED` and notifies each applicant.

Tests: `python manage.py test apps.clubs`.

### Adding your ViewSets

Every app has the same files:

| File | What goes there |
|---|---|
| `serializers.py` | DRF serializers |
| `permissions.py` | your custom permissions (`has_permission` + `has_object_permission`) |
| `views.py` | ViewSets only (no new function views / template views) |
| `api_urls.py` | your router |
| `tasks.py` | Celery tasks |
| `tests/` | tests, one `test_<topic>.py` per topic |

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

### Read and write serializers, filters (final)

The exam forbids one serializer for both GET and POST, and wants filters on every GET list. Both are built into the shared ViewSet:

```python
# apps/events/filters.py
from apps.abstracts.filters import CampusFilterSet  # adds ?created_after= / ?created_before=


class EventFilterSet(CampusFilterSet):
    class Meta:
        model = Event
        fields = ("category", "organizer", "club")


# apps/events/views.py
class EventViewSet(SoftDeleteModelViewSet):
    queryset = Event.objects.all()
    serializer_classes = {
        "list": EventListSerializer,
        "retrieve": EventDetailSerializer,
        "create": EventCreateSerializer,
        "update": EventUpdateSerializer,
        "partial_update": EventUpdateSerializer,
    }
    filterset_class = EventFilterSet
    search_fields = ("title", "description")
    ordering_fields = ("date", "created_at")
```

- `create` / `update` validate with the write serializer and answer with the `retrieve` one, read back through `get_queryset()` so annotated fields are there. Swagger shows the same.
- `DjangoFilterBackend`, `SearchFilter` and `OrderingFilter` are on for every ViewSet. Don't set `filter_backends = ()`.
- Not a `SoftDeleteModelViewSet`? Add `ReadWriteSerializerMixin` before `GenericViewSet`.
- `apps/abstracts/tests/test_read_write.py` fails when a ViewSet shares a serializer between GET and POST. `PENDING_SPLIT` lists the ones still to split in Epic 2; remove yours from it when you split it.

### Query budget tests (final)

Every list and detail endpoint gets a test that its query count doesn't grow with the rows (no N+1). `QueryBudgetMixin` in `apps/abstracts/testing.py` calls the endpoint with 1 row and with 21 and compares; the cache is cleared before each call, so a cached list can't hide anything. Example: `apps/abstracts/tests/test_query_budget.py`.

```python
class EventQueryTests(RedisTestMixin, QueryBudgetMixin, TestCase):
    def test_event_list(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION=bearer(self.user))
        self.assert_constant_queries("/api/v1/events/events/", self.make_event)
```

## Shared building blocks (`apps/abstracts`)

- **Soft delete.** Every `AbstractBaseModel` has `Model.objects.active()`, `.deleted()` and `.soft_delete()`.
  Rows are **not** hidden by default (admin and "restore a cancelled registration" need them), so always call `.active()` in API querysets.
- **`SoftDeleteModelViewSet`** (`apps/abstracts/viewsets.py`): hides deleted rows, `DELETE` calls `soft_delete()`. If you override `get_queryset()`, start from `super().get_queryset()`.
- **`CampusModelAdmin`** (`apps/abstracts/admin.py`): base of every model admin instead of `admin.ModelAdmin`, inlines come from `unfold.admin`. Colors and the sidebar are in `settings/admin_theme.py`: add a line there for a new model (a test fails without it). The sidebar only shows models the staff user may view. The admin speaks the user's `preferred_language`; `?lang=` doesn't work on admin lists, Django drops parameters it doesn't know.
- **`IsAdminRole`** (`apps/abstracts/permissions.py`): role `admin` or superuser. Use it for admin-only writes.
- **`notify(user_id, kind, context)`** (`apps/users/notifications.py`): in-app `Notification` + email, both in the recipient's language. Call it from your Celery task:
  ```python
  from apps.users.notifications import notify

  notify(registration.student_id, "events/reminder", {"event": event.title, "starts": starts})
  ```
  Template: `apps/<app>/templates/emails/<app>/<name>.txt` (here `apps/events/templates/emails/events/reminder.txt`). First line = subject, the rest = body, `{{ user }}` is always there:
  ```
  {% load i18n %}{% translate "Event reminder" %}
  {% blocktranslate trimmed with name=user.first_name %}Hello, {{ name }}!{% endblocktranslate %}

  {% blocktranslate trimmed %}{{ event }} starts at {{ starts }}.{% endblocktranslate %}
  ```
  The folder name sets `Notification.kind` (`events/...` -> `events`). The row and the email are saved in one transaction, so an SMTP error rolls the row back and a Celery retry doesn't make a duplicate. Deleted / deactivated users get nothing (`None`). `email=False` for in-app only.
- **Cache helpers** (`apps/abstracts/cache.py`):
  ```python
  from apps.abstracts.cache import get_or_set, invalidate_prefix, make_localized_key, params_part

  key = make_localized_key("events", "list", params_part(request.query_params))
  data = get_or_set(key, lambda: build_list(), 60)   # 60 s - write why next to it
  invalidate_prefix("events:list")                    # after create / update / delete
  ```
  Use `make_localized_key` for responses with translated text, otherwise a Russian user can get a cached English answer.
  `cache_get_or_set` is the same function as `get_or_set` (the name from the task list).

### Redis keys and TTLs

Django adds the `campus:1:` prefix itself, so `users:lang:5` is `campus:1:users:lang:5` in `redis-cli`.
Each owner adds their app's rows here.

| Key | TTL | Why |
|---|---|---|
| `users:lang:<user_id>` | 24 h | language middleware reads it on every request; cleared by `set-language` |
| `users:otp:<email>` | 5 min | email verification code, deleted when used |
| `users:otp_attempts:<email>` | 5 min | wrong tries; the 6th wrong try deletes the code |
| `users:otp_cooldown:<email>` | 60 s | one "send me a code" email per minute |
| `users:jwt_bl:<jti>` | until the token expires | logout / rotation blacklist for refresh tokens, and for the access token sent with logout (`CampusJWTAuthentication` checks it on every request); after expiry the token is dead anyway |
| `users:pwreset:<token>` | 15 min | password reset token -> user id, single use |
| `abstracts:ping:last` | 30 min | Celery heartbeat, written every 10 min |
| `rl:<scope>:<ident>:<view>.<action>:<window>s:<window_start>` | one window | rate-limit counter (`INCR` + `EXPIRE` on the first hit) |

### Live notifications (Redis pub/sub)

Every new `Notification`, from any app, is also published to the channel `notifications:<user_id>` as `{"id", "kind", "title"}` (`apps/users/pubsub.py`, called from a `post_save` signal after the commit). Listen in a second terminal:
```bash
docker compose exec web python manage.py listen_notifications --user demo.student@example.com
```
Pub/sub stores nothing: whoever is not subscribed at that moment misses the message. That's fine, the row in the database stays and `GET notifications/` shows it. If Redis is down, the notification is still saved and only a warning is logged.

## Celery

Tasks go into `apps/<app>/tasks.py` with `@shared_task`, they are found automatically.

- pass ids, not objects: `send_confirmation.delay(registration.pk)`
- start them after the data is saved: `transaction.on_commit(lambda: send_confirmation.delay(registration.pk))`
- tasks must be safe to run twice (use a flag like `reminder_sent_at`)
- no dummy tasks - every task needs a business reason (the professor will ask)

Email tasks: `autoretry_for=(SMTPException,)` with `retry_backoff=True` (see `EMAIL_TASK_OPTIONS` in `apps/users/tasks.py`). For "tell the user something" use `notify()` (above) instead of `send_mail` + `Notification.objects.create`.

`abstracts.ping` (`apps/abstracts/tasks.py`) is the example task: beat runs it every 10 min, it proves that beat and the worker work.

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

Every app has `en`, `ru` and `kk` catalogs. `en` msgstr = msgid; fill it with `msgen -o locale/en/LC_MESSAGES/django.po locale/en/LC_MESSAGES/django.po` after `makemessages -l en`.

Library messages (simplejwt, DRF) are translated too: Django merges all catalogs by msgid, so adding the English text to your app's `.po` translates the library's message. `apps/users/jwt_messages.py` does that for simplejwt (it has no Kazakh catalog, and its `ru_RU` one isn't used for `ru`).

In a `.po` file only change the `msgstr ""` lines. Never touch the first `msgid ""` / `msgstr ""` block - it's the file header.

Each user has `preferred_language` (en / ru / kk); the API answers in it - see "Language of the answer" above.

## Structure
```
apps/
  __init__.py  (needed, without it `manage.py test` finds 0 tests)
  abstracts/   AbstractBaseModel + ActiveQuerySet, SoftDeleteModelViewSet, CampusModelAdmin, SoftDeleteAdminActions, ReadOnlyInlineMixin, IsAdminRole, cache helpers
  users/       custom user (preferred_language, is_email_verified), StudentProfile, Notification, JWT auth API
  tutoring/    tutor profiles, shared Subject, sessions, bookings, reviews, seed_tutoring command
  library/     study resources, bookmarks: upload, edit, delete, protected download
  events/      events, registration with capacity check, waitlist (see docs/events/DEFENSE.md)
  clubs/       clubs, memberships with roles, join requests, announcements
  <app>/api_urls.py   API router of the app
  <app>/locale/       RU / KK translations of the app
locale/        project-level translations (language names, templates)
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

**Users.** Roles are `student`, `tutor`, `admin`. Students and tutors can register themselves, admins are created in the admin panel. Every user has a preferred language (en / ru / kk) and an email-verified flag. Students have a `StudentProfile` (student ID, faculty, year). `Notification` keeps in-app notifications from all apps. Login through the API with JWT. In the database an email is unique in any letter case, and an unknown role, language or notification kind, a blank student ID or a year outside 1-4 is refused (constraints). The admin shows a student's profile on the user page and has soft delete / restore, "mark emails as verified" and "mark as read / unread" actions.

**Tutoring.** `tutoring.Subject` is the subject table for the whole project (library uses it too). Tutors fill their tutor profile (headline, subjects, rate, "is available") and add sessions to their schedule. A tutor shows in the directory only when "is available" is on. Students book seats, can cancel before the session starts, and leave a review after it ends. Validation: seat capacity, no overlapping bookings, no overlapping sessions for a tutor, sessions only in the future.

**Library.** Logged in users browse and download resources. Tutors and admins upload; the uploader or an admin can edit / delete. Files are downloaded through a view, not a public `/media/` link. Users can bookmark resources; `download_count` is filled from Redis counters (Sprint 2). In the database a resource can't have a blank title, an unknown type or a file size of 0 (CHECK constraints), and the list filters, "my uploads", "my bookmarks" and the most-downloaded list each have an index. The admin shows a bookmarks count per resource, the bookmarks of a resource inline, and soft delete / restore actions on resources and bookmarks. The API uses separate serializers per action: a short list row, the full detail (also the answer to upload and edit), the multipart upload and the edit (where the file is optional; the uploader always comes from the token, never the body). `GET /api/v1/library/resources/` and `my-uploads/` filter with `ResourceFilterSet`: `?q=<title>`, `?subject=<id>`, `?type=<resource_type>`, `?uploader=<id>`, `?uploaded_from=` / `?uploaded_to=` (`YYYY-MM-DD`), and sort with `?ordering=-download_count` (or `bookmarks_count`, `created_at`, `title`). Each resource nests its `subject` (`id`, `name`) and `uploader` (`id`, `full_name`, `role`) and carries `bookmarks_count` and `is_bookmarked`, all from one query with `select_related`, `Count` and `Exists`: a page of 20 costs the same number of queries as a page of 1 (query budget tests in `apps/library/tests/test_nested_queries.py`). Bookmarks filter by `?subject=` / `?type=`, subjects by `?q=<name>`; an unfiltered subject list still comes from the Redis cache.

**Events.** Any logged in user can create an event and becomes the organizer. Organizer, admin or superuser can edit / delete. Registration and cancel are POST only, capacity is checked inside a transaction. Rejoining restores the same registration. Registration closes when the event starts. A full event has a waitlist (positions are never reused), the organizer marks attendance, and an event can be hosted by a club. The admin shows participants and the waitlist on the event page and can cancel or restore events, cancel registrations and remove students from the waitlist; these go through the same locks and emails as the API. Details: `docs/events/DEFENSE.md`.

**Clubs.** Logged in users create clubs (creator becomes president and member). Others send a join request, the president approves or rejects it. A rejected or kicked user can ask again after 7 days; a member who left can ask again right away. Members have roles (president / officer / member). Only the president can edit / delete the club; deleting is a soft delete and frees the name. Clubs have an optional logo (needs Pillow) and announcements for members.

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
- `Cannot use ImageField because Pillow is not installed` / `No module named 'celery'` / `'rest_framework'` / `'unfold'` - `uv pip install -r requirements/dev.txt`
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
- work only in your app; shared files (`settings/`, `abstracts`, `docker-compose.yml`) - tell the team lead
- new endpoints only as ViewSets; every custom permission has `has_permission` and `has_object_permission`
- every user-facing string through `_()`, translated in RU and KK
- make migrations only for your app, and `git pull` / `git merge origin/main` before `makemigrations`
- type hints + PEP8
- run ruff from the project root, not from inside your app folder
