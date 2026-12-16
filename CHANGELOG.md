# CHANGELOG

## Unreleased - Final, Sprint 3
### Fixed
- admin: logging in at `/admin/login/` without `?next=` opens the admin (`LOGIN_REDIRECT_URL`)
- events: free seats in the event detail could be up to 60 s old (Redis key `events:spots:<id>`); they are counted in the query now and the key is gone (E3-03)
- seed_demo: a tutor was waiting for the full event, so cancelling a seat promoted nobody; now it's a student (`demo.student4@example.com`), and a re-run puts the full event and its waitlist back (E3-04)
- library: the answer to `POST /resources/<id>/bookmark/` showed the resource as it was before the bookmark (`is_bookmarked: false`, old count); it is read again after saving (E3-07)

### Changed
- events (E3-03): `organizer` and `club` are nested objects instead of ids, as are `event` and `student` in registrations and waitlist entries; bodies still send ids. `available_spots` comes from an annotation; new `registrations_count` everywhere, `waitlist_count` and `is_registered` in the detail
- abstracts: `count_related()` in `querysets.py`, the subquery count shared by users and events
- users (E3-01): `GET /users/<id>/`, `GET/PATCH /users/me/` and `set-language` also return the nested `student_profile` and `clubs_count`, `registrations_count`, `unread_notifications`, all from one annotated query plus one `Prefetch`
- users (E3-01): student profiles nest `user` (`{id, full_name, email}`) instead of the id; `user_email` removed. Writes still send `user` as an id
- seed_demo (E3-02): notifications of every kind, read and unread; a re-run puts `read_at` back
- library serializers (E3-07): `subject` and `uploader` are nested objects (`{id, name}` and `{id, full_name, role}`, no email) instead of ids; `subject_name` / `uploader_name` removed. Uploads still send `subject` as an id
- library views (E3-07): `bookmarks_count` annotated with one `Count` (soft-deleted bookmarks don't count) next to the `Exists` for `is_bookmarked`; the bookmark list loads its resources with one annotated `Prefetch`

### Added
- events (E3-04): no `Any` left; the `apps/events/**` line is gone from `ruff.toml`, so `ANN401` is on for the whole project
- events tests (E3-03): query budgets (1 row vs 21) for every list and detail, nested fields, counts, `is_registered` per user
- users (E3-02): no `Any` left; the `apps/users/**` line is gone from `ruff.toml`
- users tests (E3-01): query budgets (1 row vs 21) for every list and detail, nested profile, counts
- library: `bookmarks_count` on resources, `?ordering=-bookmarks_count`
- library (E3-08): no `Any` left (`*args` / `**kwargs` and cached rows typed as `object`); the `apps/library/**` line is gone from `ruff.toml`, so `ANN401` checks library like the rest of the project. Already in place from earlier sprints and checked again: `viewsets.py` merged into `views.py`, the `en` catalog, the library block of `seed_demo` (resources with real files and bookmarks)
- users (E3-11): new notifications are published to the Redis channel `notifications:<user_id>`; `python manage.py listen_notifications --user <id or email>` prints them live
- admin: django-unfold theme with a sidebar per app (icons, only the models the user may view), `CampusModelAdmin` as the shared base class, sidebar and unfold texts in `ru` and `kk`. New package: run `uv pip install -r requirements/dev.txt`, or `docker compose build`
- library tests (E3-07): query budgets (1 row vs 21) for the resource list (also filtered and ordered), `my-uploads`, detail with many bookmarks, bookmark list and subject list; nested fields, counts, per-user `is_bookmarked`

## Unreleased - Final, Sprint 2
### Changed
- events serializers (E2-02): `EventSerializer` split into list / detail / create / update; `EventViewSet` is off `PENDING_SPLIT`. Swagger shows no body for `register`, `cancel_registration`, `join_waitlist` and `check_in`
- users serializers (E2-01): `AdminUserSerializer`, `MeSerializer` and `StudentProfileSerializer` split into list / detail / create / update; `PATCH /me/` has its own `MeUpdateSerializer`. `UserViewSet` and `StudentProfileViewSet` are off `PENDING_SPLIT`
- users: `?unread=false` on notifications now returns only read ones (it used to be ignored)
- library serializers (E2-04): `ResourceSerializer` split into `ResourceListSerializer` (short row), `ResourceDetailSerializer` (every field, also the answer to upload and edit), `ResourceCreateSerializer` (multipart upload, file checked by `validators.py`) and `ResourceUpdateSerializer` (file optional, a new file is checked again); `SubjectSerializer` split into list / detail / write. `ResourceViewSet` and `SubjectViewSet` are off `PENDING_SPLIT`
- library views (E2-04): the hand-written `?q=` / `?subject=` / `?type=` parsing replaced by `ResourceFilterSet`; the bookmark list nests the short resource row
- library: `PUT` on a resource no longer needs the file again

### Added
- events filters (E2-02): `EventFilterSet` (`date`, `date_from`, `date_to`, `category`, `organizer`, `club`, `has_spots`) for the list, `upcoming` and `organized`, `RegistrationFilterSet` (`event`, `attended`), `WaitlistFilterSet` (`event`); search and ordering; labels in `en`, `ru`, `kk`
- users filters (E2-01): `UserFilterSet` (role, language, verified, active, `joined_from` / `joined_to`), `StudentProfileFilterSet`, `NotificationFilterSet` (`kind`, `unread`); search and ordering on notifications; labels in `en`, `ru`, `kk`
- library filters (E2-04): `ResourceFilterSet` (`q`, `subject`, `type`, `uploader`, `uploaded_from`, `uploaded_to`, plus `created_after` / `created_before`), `BookmarkFilterSet` (`subject`, `type`), `SubjectFilterSet` (`q`); `?ordering=` by `download_count`, `created_at`, `title`; `my-uploads` takes the same filters; a filtered subject list skips the cache
- library tests: list / detail / write shapes, each filter, bad filter values are a 400, ordering, bookmark and subject filters
- library translations: filter labels in `en`, `ru`, `kk`

## Unreleased - Final, Sprint 1
### Fixed
- users: the admin add / edit form kept the email as typed, so `DUP@kbtu.kz` could be saved next to `dup@kbtu.kz` and that user's login was a 500; the form lowercases it now and a unique constraint on `UPPER(email)` refuses the duplicate in the database (E1-01)
- events: restoring a deleted event emailed "Event cancelled" to the participants; now "The event is on again."
- users: a bulk `User.objects.filter(...).soft_delete()` left `is_active` on; it blocks the login now, same as `user.soft_delete()`

### Changed
- events models (E1-02): `help_text` on every field; indexes for `?category=` and "organized by me" sorted by date, and partial indexes (active rows only) for participants of an event and "my registrations"; CHECK constraints: title and location not blank, waitlist position at least 1 (migration 0006)
- events admin (E1-02): participants and waitlist on the event page (read-only), sortable "registered" and "waiting" columns, fieldsets, `date_hierarchy`
- users models (E1-01): `help_text` on every field; default ordering for `User` (`id`) and `StudentProfile` (`student_id`), notifications `-created_at, -id`; indexes for the user and profile list filters, "my notifications" and the nightly purge of unverified accounts; CHECK constraints: valid role, language and notification kind, title and student ID not blank, year of study 1-4 (migration 0006)
- users: student ID accepts only Latin letters and digits, in the admin and in the API
- users admin (E1-01): student profile inline on the student's page (read-only, with a link), fieldsets, `deleted_at` column and filter, `date_hierarchy`, search by student ID; the add form also asks for the language and "email verified"
- `SoftDeleteAdminActions` moved from library to `apps/abstracts/admin.py`, so every app can use it; the actions now need the delete / change permission
- library models (E1-04): `help_text` on every field; ordering `-created_at, -id` so pages stay stable; indexes for the list filters (`subject`, `resource_type`), "my uploads", "my bookmarks", the most-downloaded list and soft delete (`deleted_at`); CHECK constraints: title not blank, valid `resource_type`, `file_size` at least 1 byte (migration 0010)
- library admin (E1-04): fieldsets, `autocomplete_fields` for subject and uploader, `BookmarkInline` on the resource page, annotated bookmarks count column (sortable, no query per row), `date_hierarchy`
- library translations: new help texts and admin labels in `en`, `ru`, `kk`

### Added
- events admin: cancel / restore events, cancel registrations, remove from the waitlist. They use the same event lock and signals as the API: participants get the email, the next student on the waitlist gets the seat
- events tests: constraints, translated help text, admin query budgets, pages and actions
- abstracts: `ReadOnlyInlineMixin` for admin inlines
- users admin: soft delete / restore on all three models (an admin can't delete their own account), "mark emails as verified", "mark notifications as read / unread"
- abstracts: `.restore()` on `ActiveQuerySet`, the opposite of `.soft_delete()`
- users tests: every constraint, help text and its translations, admin forms, inline and actions
- library admin: soft delete / restore actions on resources and bookmarks (`SoftDeleteAdminActions` mixin)
- library tests: CHECK constraints, help text on every field, admin list query budget, inline, actions

## Unreleased - Final, Sprint 0
### Fixed
- tutoring: `meeting_url` went to every logged-in user; now only the tutor, admins and students with a confirmed booking (T1, E0-11)
- tutoring: internal task flags `reminder_sent_at` / `review_requested_at` were in the API output (T2)
- tutoring: `filter_backends = ()` switched off filtering, search and ordering on all four ViewSets (T3)
- tutoring: sessions showed no seats; `booked_count` and `spots_left` added, annotated once per query (T4)
- tutoring: the tutor directory cache held only ids and still queried the database; it now holds the whole page (T5)
- library: the bookmark list ran one query per row (nested `is_bookmarked`); now flat (L1, E0-10)
- library: `bookmark` / `unbookmark` had no rate limit; now 20/m per user (L3)
- clubs: `?club=abc` on announcements was a 500 (the text went into the query); now 403 (C1, E0-09)
- clubs: `filter_backends = ()` switched off filtering, search and ordering on all three ViewSets (C2)
- clubs: the club list cache key missed `page_size` / `ordering` and the host of the absolute `next` / `previous` links (C3)
- clubs: memberships had no default order, so pages were unstable; ordered by `-joined_at, id` (C5, migration 0004)
- clubs: a kicked member could apply again at once; now the same 7-day wait as a rejection (C7)
- clubs: `ChangeRoleSerializer` uses the model's role choices; typo "doesn't exists" fixed in code and `.po` (C8)
- users: an access token kept working for up to 15 min after logout; logout now blacklists it too and `CampusJWTAuthentication` rejects it (U3, E0-08)
- demo accounts from `seed_demo` / `seed_tutoring` could not log in: they were created with unverified emails (E0-04)

### Removed
- clubs: the `clubs:members_count` Redis cache and the dead `ClubSerializer.get_member_count`; nothing read them, `members_count` comes from the queryset annotation (C4)
- midterm HTML pages and everything only they used: template views and forms in users, events, library and tutoring, `templates/`, their URLs (`/users/`, `/events/`, `/library/`, `/tutoring/`) and `test_legacy.py` files; `django-bootstrap5`
- `main.py` (empty PyCharm stub)

### Changed
- tutoring admin: `list_select_related` on every list, so the review list no longer queries per row (T6)
- library admin: bookmarks use `list_select_related`, `autocomplete_fields`, filters (L4)
- clubs admin: membership inline on the club page, approve / reject actions, `list_select_related`, `autocomplete_fields`, fieldsets (C6)
- users admin: student profiles and notifications use `list_select_related` and `autocomplete_fields` for the user (U2, E0-08)
- `/` redirects to Swagger (`/api/docs/`); `LOGIN_URL` is the admin login
- same layout in every app: `views.py` (ViewSets), `api_urls.py` (router), `tests/` package. library `viewsets.py` -> `views.py`, tutoring `urls.py` -> `api_urls.py`, clubs `tests.py` -> `tests/test_api.py`
- events admin form moved into `admin.py` (`EventAdminForm`); `forms.py` removed
- defense notes moved from the apps to `docs/events/` and `docs/tutoring/`

### Added
- library: `en` catalog, so every app has `en`, `ru`, `kk` (L5)
- `seed_demo` management command and its tests (were only local)
- `CampusPagination` (`apps/abstracts/pagination.py`), default for every list: `count`, `total_pages`, `current_page`, `page_size`, `next`, `previous`, `results`; `?page_size=` up to 100 (E0-02)
- `ReadWriteSerializerMixin` (in `SoftDeleteModelViewSet`): `serializer_classes` per action, create / update answer with the detail serializer; `CampusAutoSchema` shows that in Swagger; `CampusFilterSet` base with `created_after` / `created_before`; test that fails when GET and POST share a serializer (E0-03)
- `seed_demo`: every model of every app gets rows (student profiles and notifications added), one demo student per language, `--flush` to start from an empty database (E0-04)
- `QueryBudgetMixin.assert_constant_queries()` in `apps/abstracts/testing.py`: same query count for 1 and 21 rows, cache cleared before each call (E0-05)
- ruff `ANN401` (no `Any` in annotations) on for the whole project; `abstracts` and `settings` are clean, each app has a per-file ignore its owner removes in Epic 3; one ruff config (`ruff.toml`), the stray copy in `pyproject.toml` removed (E0-06)

## 1.20.0 - 03.12.2026 - Endterm plan alignment
### Added
- events: Sprint 1-3 work (2.2-2.7) brought to main from `sprint1/events-viewsets-permissions`: ViewSets, permissions, Redis cache and rate limits, Celery tasks, EN / RU / KK translations, API tests. Only `apps/events/` was taken; the branch's own notification outbox (`NotificationDelivery`) and its tutoring revert were left out
- events: email templates moved to `apps/events/templates/emails/events/`, tasks use the shared `notify()`
- settings: beat entries `events-send-reminders` (every 15 min), `tutoring-send-session-reminders` (every 10 min), `tutoring-request-reviews` (hourly); every entry has a comment explaining its interval
- clubs: tests for kick, `change_role`, announcement read / post permissions
- library: `BookmarkViewSet` no longer fails during Swagger schema generation

### Changed
- clubs: API router moved to `api_urls.py`, served at `/api/v1/clubs/` (it was at `/clubs/`); ViewSets registered as `clubs/`, `memberships/`, `announcements/`
- clubs: notification emails go out in a per-recipient `send_club_email` task
- events: `register` on a full event answers in the shared error format plus `waitlist_available`

### Fixed
- clubs: `memberships/` and `announcements/` lists were unreachable, the club `<pk>/` route took them; the announcement permission test expected that 405
- tutoring: beat entries lost in the clubs PR (#37) merge are back
- library: `MEDIA_ROOT` is no longer served at `/media/`; files only go out through `resources/<id>/download/`
- home page: 500 for anonymous visitors (`{% url 'login' %}` -> `users:login`)
- `.gitignore`: removed the pasted `cat > .gitignore <<'EOF'` / `EOF` lines

### Removed
- clubs: unused template views, forms and templates (their URLs no longer existed)

## 1.19.0 - 03.12.2026 - Sprint 3: library translations and tests (4.6 / 4.7)
### Added
- library: RU and KK translations in `apps/library/locale/` (resource types, field names, permission and validator errors, notifications)
- library: translatable field names (migration 0009)
- library: tests split into `apps/library/tests/` (87 tests): API ports of the old view tests, bookmarks, role rules, Redis, Celery tasks, translations

### Fixed
- library: "File is too large" message is translatable
## 1.18.0 - 03.12.2026 - Shared platform (EPIC 0) and users Sprints 1-3
### Added
- abstracts: one error format for the API, `{"detail": ..., "code": ...}`; 400s add per-field `errors`; `Model.full_clean()` errors become 400 instead of 500 (0.3)
- abstracts: `UserLanguageMiddleware` - language per request: `?lang=` > user's `preferred_language` (JWT or session, cached in Redis 24 h) > `Accept-Language` > `en`; `kz` = `kk`; `Content-Language` header (0.9)
- users: `notify(user_id, kind, context)` - `Notification` row + email in the recipient's language, rendered from `emails/<kind>.txt`; one transaction, so a Celery retry after an SMTP error doesn't duplicate it (0.10)
- abstracts: `abstracts.ping` Celery heartbeat every 10 min (Redis key `abstracts:ping:last`) (0.7)
- abstracts: `cache_get_or_set` (same as `get_or_set`) (0.5)
- users: `purge_unverified_users` (daily 03:00, accounts unconfirmed for 72 h; never staff or anyone who has logged in) and `purge_old_read_notifications` (weekly, read more than 90 days ago) (1.6)
- users: welcome notification after the email is confirmed
- users: email templates for OTP, password reset and welcome in EN / RU / KK (1.7)
- users / abstracts: `en` catalogs; simplejwt login and token errors translated to RU / KK (`apps/users/jwt_messages.py`)
- users: translated verbose names for `User` fields and admin sections (migration `0005`)
- tests: language middleware, error format, notify, purge tasks, ping, full register -> verify -> login -> me -> logout flow, translated auth errors, resend-otp rate limit (332 tests)
- README: error format, language order, users endpoints and tasks, `notify()` how-to, Redis keys / TTL table
- `.env.example`: `CAMPUS_EMAIL_HOST`, `CAMPUS_EMAIL_PORT`

### Changed
- `register` answers in the `preferred_language` sent in its body; `set-language` answers in the new language
- OTP and password reset emails are rendered from templates instead of strings in `tasks.py`
- tests: field errors are read from `response.data["errors"]` (users, one library test); the tutoring translation test sends `?lang=`, because the middleware now picks the language per request

### Fixed
- rate-limit tests could fail when their calls crossed a minute boundary (fixed windows); `FrozenRateLimitClockMixin` pins the limiter's clock
- root `locale/` had the language names (English / Russian / Kazakh) untranslated

## 1.17.0 - 02.12.2026 - Sprint 2: clubs Redis caching, rate limits, and Celery tasks (3.4 / 3.5)
### Added
- clubs: Redis caching in `apps/clubs/cache.py` for club lists (`clubs:list:<params>`, 5 min TTL) and member counts (`clubs:members_count:<id>`, 5 min TTL) with immediate invalidation on create, update, delete, approve, kick, leave, and presidency transfer
- clubs: `@rate_limit` decorators on club join (`5/m`), club leave (`5/m`), club creation (`10/m`), and announcement creation (`10/m`)
- clubs: Celery tasks in `apps/clubs/tasks.py` (`notify_president_new_request`, `notify_applicant_decision`, `broadcast_announcement`, and daily `expire_stale_join_requests` for 14-day-old pending requests) triggered via `transaction.on_commit`
- clubs: daily `clubs-expire-stale-join-requests` schedule entry in `CELERY_BEAT_SCHEDULE`
- clubs: unit tests for Redis caching/invalidation, `429` rate limits, and all four Celery tasks

## 1.16.0 - 02.12.2026 - Sprint 2: library Redis and Celery
### Added
- library: Redis cache for the subject list (1 h) and the popular list (25 h)
- library: download counter in Redis (`INCR`), saved to the DB nightly
- library: rate limits, upload 10/m and download 20/m per user
- library: Celery tasks `process_uploaded_file`, `notify_subject_bookmarkers`, `send_library_email`
- library: periodic tasks `recompute_popular_resources` (02:00) and `purge_deleted_resource_files` (03:30)
- library: `file_size` and `page_count` on `Resource`
- requirements: `pypdf` for PDF page counting

### Fixed
- library: `Resource` verbose name is translatable

## 1.15.0 - 02.12.2026 - Sprint 1: library fixes
### Changed
- library: every permission class has both `has_permission` and `has_object_permission`
- library: bookmarks hide deleted resources with `.active()` instead of a raw `deleted_at` filter
- library: validator messages ("Unsupported file type", "File is too large") are translatable
- library: docstrings for serializers; `Resource` has translated verbose names

### Removed
- library: unused `mixins.py`

## 1.14.0 - 30.11.2026 - Sprint 1: tutoring API (5.2 / 5.3)
### Added
- Tutoring profile, session, booking and review ViewSets, serializers and DefaultRouter
- Profile actions: me (GET/PATCH), reviews, available_sessions, stats; directory subject/q filters
- Session actions: book, cancel, students, my_schedule; booking cancel and my_bookings
- IsTutorOwner, IsBookingStudent and IsReviewAuthor, each with global and object checks
- Shared transactional booking service: student/session row locks, capacity and overlap validation, rebooking
- Review author ownership, completed confirmed booking validation and a 7-day edit window
- EN/RU/KK source and compiled catalogs for tutoring validation and permission messages
- API and PostgreSQL concurrency tests, seed regression check, Russian defense guide

### Changed
- Calls to Model.full_clean() are preserved; model errors become API 400 responses
- Profile/session/review DELETE uses soft deletion; session cancellation/deletion cancels its bookings
- Deleted bookings no longer occupy seats or cause overlap failures; API queries use active records
- Old tutoring HTML views/routes moved to legacy modules; one shared URL include preserves their URLs
- Tests moved to apps/tutoring/tests/; existing HTML coverage retained

### Verified
- Sprint 0 task 5.1 is already on main: shared Subject, nullable reminder/review-request flags
- No model migration needed; Redis/rate limits/Celery notifications remain Sprint 2 work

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
