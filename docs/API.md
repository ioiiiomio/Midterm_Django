# API reference

Base URL: `/api/v1/`. Try everything in Swagger: `/api/docs/` (schema: `/api/schema/`).

Every endpoint needs `Authorization: Bearer <access>`, except the ones under `users/auth/`.
The access token lives 15 minutes, the refresh token 7 days.

## Common rules

### Pages

Every paginated list answers like this. `?page=2` picks the page, `?page_size=50` the size (20 by default, 100 at most).

```json
{"count": 45, "total_pages": 3, "current_page": 1, "page_size": 20, "next": "...?page=2", "previous": null, "results": []}
```

Not paginated: `events/<id>/participants/`, `events/my_registrations/` and `resources/popular/` (top 10).

### Filters

Each list has its own filters (below), and `?ordering=` (`-` in front means descending). Most also take `?search=`.
Lists in users, events, clubs and library also take `?created_after=` and `?created_before=`.

### Errors

```json
{"detail": "Only administrators can do this.", "code": "permission_denied"}
```

A 400 also lists the messages per field:

```json
{"detail": "A user with this email already exists.", "code": "invalid", "errors": {"email": ["A user with this email already exists."]}}
```

| Status | Meaning |
|---|---|
| 400 | the data breaks a rule |
| 401 | no token, or it expired or was logged out |
| 403 | logged in, but not allowed |
| 404 | doesn't exist, or is hidden from this user |
| 429 | rate limit; `detail` says how many seconds to wait |

### Language

`?lang=ru` wins, then the user's `preferred_language`, then the `Accept-Language` header, then English. Codes: `en`, `ru`, `kk`.

### Serializers

GET and POST never share a serializer. A list returns a short row; create and update answer with the detail one.

## Users: `/api/v1/users/`

| Endpoint | Who | Limit | What |
|---|---|---|---|
| `POST auth/register/` | anyone | 5/min per IP | student or tutor account; emails a 6-digit code |
| `POST auth/verify-otp/` | anyone | 5/min per IP | confirms the email |
| `POST auth/resend-otp/` | anyone | 3/min per IP, and one per 60 s per email | new code |
| `POST auth/login/` | anyone | 10/min per IP | `access`, `refresh` and the user; 403 if the email isn't confirmed |
| `POST auth/refresh/` | anyone | - | new token pair; the old refresh token stops working |
| `POST auth/logout/` | anyone | - | blocks the refresh token and the access token |
| `POST auth/password-reset-request/` | anyone | 3/min per IP | emails a one-time token (15 min) |
| `POST auth/password-reset-confirm/` | anyone | 5/min per IP | sets the new password |
| `GET, PATCH me/` | logged in | - | own account with profile and counts; edits name and language |
| `POST set-language/` | logged in | - | `en` / `ru` / `kk` |
| `POST change-password/` | logged in | 5/min | needs the old password |
| `POST deactivate/` | logged in | 5/min | closes own account |
| `GET, POST /`, `GET, PUT, PATCH, DELETE <id>/` | admin (`GET <id>/`: also yourself) | - | all accounts |
| `student-profiles/` CRUD | student: own, admin: all | - | student ID, faculty, year |
| `notifications/` list, detail, delete | owner | - | plus `<id>/mark-read/`, `mark-all-read/`, `unread-count/` |

Filters: users `role`, `preferred_language`, `is_email_verified`, `is_active`, `joined_from`, `joined_to`; profiles `faculty`, `year_of_study`; notifications `kind`, `unread`.

## Events: `/api/v1/events/`

| Endpoint | Who | Limit | What |
|---|---|---|---|
| `GET events/`, `<id>/` | logged in | - | list and detail |
| `POST events/` | logged in | 10/min | the creator becomes the organizer |
| `PUT, PATCH events/<id>/` | organizer, admin | 10/min | participants get an email if the date or place changes |
| `DELETE events/<id>/` | organizer, admin | - | soft delete; participants get an email |
| `POST events/<id>/register/` | student | 5/min | takes a seat; a full event answers 400 with `"waitlist_available": true` |
| `POST events/<id>/cancel_registration/` | registered student | 5/min | frees the seat for the next in the waitlist |
| `POST events/<id>/join_waitlist/` | student | 5/min | only for a full event that hasn't started |
| `GET events/<id>/participants/` | organizer, admin | - | who is coming |
| `GET events/upcoming/` | logged in | - | next 7 days |
| `GET events/organized/`, `my_registrations/` | logged in | - | own events, own registrations |
| `registrations/` list, detail, delete | the student, organizer, admin | - | delete = cancel |
| `POST registrations/<id>/check_in/` | organizer, admin | - | only after the event starts |
| `waitlist/` list, delete | the student | - | own places in the queue |

Filters: events `date`, `date_from`, `date_to`, `category`, `organizer`, `club`, `has_spots`; registrations `event`, `attended`; waitlist `event`.

## Clubs: `/api/v1/clubs/`

| Endpoint | Who | Limit | What |
|---|---|---|---|
| `GET clubs/`, `<id>/` | logged in | - | detail shows pinned announcements and your membership |
| `POST clubs/` | logged in | 10/min | the creator becomes president |
| `PUT, PATCH, DELETE clubs/<id>/` | president, admin | - | soft delete frees the name |
| `POST clubs/<id>/join/`, `leave/` | logged in | 5/min | join sends a request to the president |
| `GET clubs/<id>/members/` | logged in | - | approved members |
| `GET clubs/<id>/pending_requests/` | president, officer, admin | - | who is waiting |
| `POST clubs/<id>/transfer_presidency/` | president, admin | - | to an approved member |
| `GET clubs/my_clubs/` | logged in | - | clubs you are a member of |
| `memberships/` list, detail | own; president, officer: their club; admin: all | - | |
| `DELETE memberships/<id>/` | president, admin | - | removes a member |
| `POST memberships/<id>/approve/`, `reject/` | president, officer, admin | - | the applicant gets an email |
| `POST memberships/<id>/change_role/` | president, admin | - | officer or member |
| `GET announcements/?club=<id>` | approved members, admin | - | `club` is required unless you are an admin |
| `POST announcements/` | president, officer, admin | 10/min | every member gets an email |
| `PUT, PATCH, DELETE announcements/<id>/` | author, president, admin | - | |

Filters: clubs `q`, `category`, `president`; memberships `status`, `club`, `role`; announcements `club`, `is_pinned`.

After a rejection or a removal a user can ask to join again in 7 days; after leaving, right away.

## Library: `/api/v1/library/`

| Endpoint | Who | Limit | What |
|---|---|---|---|
| `GET resources/`, `<id>/` | logged in | - | files with bookmark count and "bookmarked by me" |
| `POST resources/` | tutor, admin | 10/min | PDF, Word, PowerPoint or TXT, up to 10 MB (multipart) |
| `PUT, PATCH, DELETE resources/<id>/` | uploader, admin | - | the file is optional on edit |
| `GET resources/<id>/download/` | logged in | 20/min | files have no public link |
| `POST resources/<id>/bookmark/`, `unbookmark/` | logged in | 20/min | |
| `GET resources/popular/`, `my-uploads/` | logged in | - | top 10 by downloads (`?subject=`); own uploads |
| `bookmarks/` list, delete | owner | - | |
| `subjects/` CRUD | read: logged in, write: admin | - | shared with tutoring |

Filters: resources `q`, `subject`, `type`, `uploader`, `uploaded_from`, `uploaded_to`; bookmarks `subject`, `type`; subjects `q`.

## Tutoring: `/api/v1/tutoring/`

| Endpoint | Who | Limit | What |
|---|---|---|---|
| `GET tutors/`, `<id>/` | logged in | - | directory with subjects and rating; only available tutors unless `?is_available=false` |
| `POST tutors/`, `PUT, PATCH, DELETE <id>/` | tutor, own profile | - | |
| `GET, PATCH tutors/me/` | tutor | - | own profile |
| `GET tutors/<id>/reviews/`, `available_sessions/`, `stats/` | logged in | - | |
| `GET sessions/`, `<id>/` | logged in | - | `meeting_url` only for the tutor, admins and booked students |
| `POST sessions/`, `PUT, PATCH, DELETE <id>/` | tutor, own sessions | - | deleting cancels the bookings |
| `POST sessions/<id>/book/` or `POST bookings/` | student | 5/min together | takes a seat |
| `POST sessions/<id>/cancel/` | tutor, own session | - | cancels the bookings and emails the students |
| `GET sessions/<id>/students/`, `my_schedule/` | tutor, own sessions | - | |
| `bookings/` list, detail, `my_bookings/` | student, own | - | |
| `POST bookings/<id>/cancel/` | student, own | 5/min | only before the session starts |
| `GET reviews/`, `<id>/` | logged in | - | |
| `POST reviews/` | student | 3/min | after a session they had booked |
| `PUT, PATCH, DELETE reviews/<id>/` | author | - | editing is open for 7 days |

Filters: tutors `subject`, `q`, `is_available`, `min_rating`; sessions `subject`, `starts_from`, `starts_to`, `has_spots`; bookings `status`, `subject`, `starts_from`, `starts_to`; reviews `tutor`, `rating`, `created_from`, `created_to`.
