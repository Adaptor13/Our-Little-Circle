# CLAUDE.md — Our Little Circle

A Django 6.1 social-planning app. Members plan outings with privacy and membership rules, search and filter them, and track a status (planned, confirmed, completed) plus archiving. Each outing has an optional start time and reminder. Members suggest activities, comment on them, and vote in one of three styles (single, multiple, or ranked). Outings have a banner (the cover) and, once they're over, a shared **Memories** photo album for everyone who went, plus a meeting location with a Google Maps preview and optional geocoding. Also included: `.ics` export, an upcoming-outings map, member profiles, friends, in-app notifications with optional email, **Plan the next meetup** (roll an outing over with the same people), **Circles** (lasting friend groups with a bucket list, joined by invitation), an optional **RSVP deadline**, and a participant-only **outing chat** (JSON + polling). The whole UI is in **English, Malay and Simplified Chinese**. The UI is a custom design system layered on Bootstrap 5, with a park-day identity (see **UI layer**).

## Commands (PowerShell, run from this folder)

```powershell
..\Scripts\python.exe manage.py runserver        # dev server at http://127.0.0.1:8000/
..\Scripts\python.exe manage.py test             # full suite (878 tests, no internet needed)
..\Scripts\python.exe manage.py check
..\Scripts\python.exe manage.py makemigrations --check --dry-run
..\Scripts\python.exe manage.py sync_outing_locations [--resolve-short-links] [--geocode]
..\Scripts\python.exe manage.py send_outing_reminders [--dry-run]     # every ~5–15 min; also "RSVPs close tomorrow"
..\Scripts\python.exe manage.py archive_past_outings [--days 30] [--dry-run]
..\Scripts\python.exe manage.py generate_thumbnails [--all]           # backfill photo thumbnails
..\Scripts\python.exe manage.py send_test_email you@example.com      # check the configured mailer
..\Scripts\python.exe manage.py update_translations [--check]; ..\Scripts\python.exe manage.py compile_translations [--check]  # code → .po, .po → .mo (pure Python)
```

- The venv is the **parent** directory (`myworld/`): `..\Scripts\python.exe`, or activate it with `..\Scripts\Activate.ps1`. Dependencies are pinned in `requirements.txt` (Django 6.1.2, Pillow 13.0.0, WhiteNoise 6.12.0). Keep it that small. Network code uses `urllib`.

## Config, secrets and git

- `settings.py` reads everything sensitive from the environment via `my_little_circle/env.py`, a dependency-free `.env` loader in which real environment variables win.
- Variables:
  - Django core: `DJANGO_DEBUG` (default **False**), `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, and `DJANGO_TIME_ZONE` (interprets start times and reminders).
  - Maps: `GOOGLE_MAPS_EMBED_API_KEY`, `SHORT_LINK_RESOLUTION_ENABLED`, and `SHORT_LINK_TIMEOUT_SECONDS`.
  - Geocoding: `GEOCODING_ENABLED` (default **False**), `GEOCODING_URL`, `GEOCODING_TIMEOUT_SECONDS`, and `GEOCODING_USER_AGENT`.
  - Email: `DJANGO_EMAIL_BACKEND` = `console` (empty) | `smtp` (`DJANGO_EMAIL_HOST/PORT/HOST_USER/HOST_PASSWORD/USE_TLS/USE_SSL`) | `brevo` (`BREVO_API_KEY`) or a dotted path; `DJANGO_EMAIL_TIMEOUT` (10 s), `DEFAULT_FROM_EMAIL`, `PASSWORD_RESET_TIMEOUT_HOURS` (24), `NOTIFICATION_EMAILS_ENABLED` (**False**), `SITE_URL`. `DJANGO_LOG_LEVEL` (WARNING).
  - Deploy: WhiteNoise right after `SecurityMiddleware`; `STATIC_ROOT` `staticfiles/` (`CompressedStaticFilesStorage`, git-ignored); HSTS via `DJANGO_SECURE_HSTS_SECONDS` (0). **Deploy/update guide: `docs/2026-12-09-pythonanywhere-deployment-update.md`.** PythonAnywhere's free tier has **no outbound SMTP**: use `brevo` there. `LOGGING` sends errors to stderr (the PA error log); `django` logs at ERROR so 404s stay quiet.
  - `env_bool(..., blank_is_default=True)` for on-by-default security switches (`DJANGO_SECURE_COOKIES`, `DJANGO_EMAIL_USE_TLS/SSL`), so a blank line can't weaken them.
  - Photos: `MEMORIES_MAX_PER_OUTING` (20). `.env.example` documents them all.
- `get_secret_key()` returns a dev-only key when DEBUG is on and no key is set. When DEBUG is off it **refuses** a missing key, a key shorter than 50 characters, or a `django-insecure-…` key.
- Never hardcode secrets, never commit `.env`, and never print the key. Add new settings to `.env.example` with an empty or safe placeholder.
- The git root is `myworld/`, which is also the venv. The root `.gitignore` starts with `/*` and then lists back in only `my_little_circle/`, `README.md`, and `.gitignore`. `my_little_circle/.gitignore` ignores `.env`, the DB, `media/`, caches, and IDE files. `test_settings_env.py` checks tracked ∪ would-be-staged files. Don't commit unless asked.
- **Encoding:** source files are UTF-8 without a BOM. Don't rewrite them with Windows PowerShell 5.1 `Get-Content`/`Set-Content`, which garbles `“ ” ’`. Use the Edit tool or Python.

## Layout

- `my_little_circle/` holds settings (including the `outings.context_processors.notifications` processor) and the root URLconf.
- `outings/` is the only app. Extra modules: `maps.py` (location parsing, short links), `geocoding.py`, `images.py` (resize, strip EXIF, thumbnails), `notifications.py` (`notify()`), `calendar.py` (`.ics`), `qr.py` (dependency-free QR encoder, `to_svg()`/`to_png()`), `sharing.py` (share text, email fallback link), `mail.py` (console + Brevo mailers), `checks.py` (deploy checks), `signals.py` (auto Profile), `auth_backends.py` (username-or-email login), `meetups.py` (plan-next and circle-outing services), `circle_views.py` (all circle views, incl. invitations), `chat.py` + `chat_views.py` (outing chat), `memory_views.py` (Memories album; `views.py` holds the rest), `language.py` (language per member), `js_strings.py` (text used by scripts), `templatetags/outings_extras.py` (`|display_name`, `|get_item`, `|mod`, `{% icon %}`, `{% avatar %}`), `management/commands/`.
- `templates/registration/`: login, register, the four `password_reset_*.html` pages plus `password_reset_email.txt`/`_subject.txt`, and partials `_auth_brand.html`, `_password_toggle.html`. `templates/404.html` extends base; `500.html` is standalone (no context processors).
- Shared partials: `_status_badge`, `_vote_tally`, `_list_vote_button`, `_meeting_place`, `_gallery_carousel`. `outings/static/outings/` holds `css/app.css` (the design system), `js/app.js` (progressive enhancements), and `img/contours*.svg` (generated topographic artwork).
- `locale/{ms,zh_Hans}/LC_MESSAGES/django.po` (+ committed `.mo`). `docs/YYYY-MM-DD-*.md` are dated decision logs. Add a new one for significant changes.

## Accounts, email and password reset (details: `docs/2026-12-09-email-password-reset.md`)

- **Email** is required at registration, private (never shown or searched) and **unique ignoring case** via `clean_account_email()`. Old accounts without one still work and see the `add-email-nudge`.
- **Reset flow** (routed before `auth.urls`): `CirclePasswordResetView` → `password_reset_done` → `CirclePasswordResetConfirmView` → `password_reset_complete`. It never reveals whether an address exists, links expire after `PASSWORD_RESET_TIMEOUT`, and the email includes the username (login is by username).
- **Login with username or email:** `AUTHENTICATION_BACKENDS` = `outings.auth_backends.UsernameOrEmailBackend` then `ModelBackend` (kept so older sessions stay valid). Exact username wins; else, if the text has `@`, exactly one `email__iexact` match among non-blank emails (duplicates are refused, never guessed); `is_active` and the timing hash are kept. `CircleLoginView` uses `CircleAuthenticationForm` ("Username or email", 254 chars). With two backends, `login()` needs `backend=LOGIN_BACKEND` (see `register`). Admin login uses the same backend.
- **Mailers (`outings/mail.py`):** `ReadableConsoleEmailBackend` (dev) and `BrevoEmailBackend` (urllib; tests patch `outings.mail._post_json`). Tests use locmem (`mail.outbox`). **Deploy checks (`outings/checks.py`):** E001 console mailer, E002 Brevo without key, W001–W004 sender/`SITE_URL`/CSRF/SMTP. Expected leftovers: security W005/W008/W021.

## Outing URLs use `public_id` (UUID), never the pk

- `Outing.public_id` is a random `UUIDField(default=uuid.uuid4, editable=False, unique=True)`. Every outing route is `<uuid:public_id>` (`/<uuid>/`, `/outings/<uuid>/invite/`, …). Views look outings up with `public_id=public_id`. Build links with `outing.get_absolute_url()`, `{% url 'outing_detail' outing.public_id %}`, or `reverse(..., args=[outing.public_id])`. **Never put `outing.id`/`outing.pk` in a URL, query string (`?expanded=`), DOM id, map JSON, or `.ics` UID.**
- The integer `id` stays the primary key, so FKs, admin, and `media/outing_images/<id>/` folders are unchanged.
- Legacy integer URLs (`/12/`) 404 on purpose (a redirect would allow enumeration). Inner ids in outing URLs (`image_id`, `join_request_id`, `user_id`) and the activity, comment, notification and friend routes stay integers. Each is already scoped by an owner, participant or recipient filter.
- Migrations 0016–0018 add, backfill and then enforce `public_id` (Django's three-step recipe for adding a unique field to existing rows). 0019 rewrites stored `Notification.url` links from integer to UUID, and reverses cleanly. See `docs/2026-12-09-uuid-outing-urls-and-access-control.md`.

## Share links and returning after login (details: `docs/2026-12-09-share-*.md`)

- Participants see the **Share this outing** card (`_share_link.html`) with `share_url` (`request.build_absolute_uri(...)`). **Exactly three controls:** Copy link (hook 7), one share action (**Share…** via `navigator.share`, hook 8, else the **Email link** from `sharing.email_share_href()`), and the QR code. Don't add per-app buttons, and never build share URLs in templates.
- `outing_qr` (`/<uuid>/qr.svg|png`) is generated on the server (no QR package, no third-party API) and returns **404 unless `can_view` and `is_participant`**, anonymous included; `Cache-Control: private, no-store`, strict CSP on the SVG.
- **Anonymous visitors on `outing_detail`** who can't view it (private *or nonexistent*) go to `login?next=<path>`; signed-in users get 404. Logging in grants nothing: `can_view` runs again.
- **Returning after auth:** a safe `next` wins (`is_safe_local_url()`), else the session `AUTH_RETURN_SESSION_KEY` set by `remember_auth_return()`, else the default. `CircleLoginView` and `register` both honour it. Never redirect to a user-supplied URL without `safe_next()` / `auth_next()` / `is_safe_local_url()`.

## Circles & next meetups (details: `docs/2026-12-11-circles-and-next-meetup.md`)

- **Golden rule:** circles and roll-overs only ever *write* `invited_members` (at creation, plus opt-in auto-invites below). **Joining needs consent** (`docs/2026-12-11-circle-invites-rsvp-and-chat-polish.md`): `circle_add_members` → `meetups.invite_to_circle()` makes a pending `CircleInvitation` (one row per circle+user; re-inviting after decline/cancel/leaving resets it) + `CIRCLE_INVITED` to `/circles/#invites`; `circle_invite_accept`/`_decline` (invitee, by circle uuid) and `circle_invite_cancel` (owner) are POST-only and 404 for anyone else. Only accepting creates the `CircleMembership`, so pending invitees get 404 on the circle. Membership itself **never grants access**, so `visible_to`/`plannable_by`, the map, `.ics`, QR and 404 rules are unchanged. Circle pages list outings through `visible_to(user)`.
- **Plan the next meetup** (`/<uuid>/plan-next/`, `outing_plan_next`): any participant who can view (`plannable_by`), **even archived or past**; the clicker becomes owner. `NextMeetupForm(source=, user=)` → `meetups.plan_next_outing()`. It copies description, visibility, voting mode, reminder, the circle (only if the user is still a member) and, optionally, location **with its derived coordinates** (no network). Votes, comments, join requests, banner and Memories are never copied (no shared media files). Approved members become invited. `Outing.previous_outing` (`SET_NULL`, `follow_ups`) drives the "Follows on from / Next meetup" lineage, shown only for outings the viewer `can_view`.
- **Circles** (`Circle`, `CircleMembership` (unique per user), `CircleIdea` bucket list with `done_at`; `Outing.circle` is `SET_NULL`). Routes are `/circles/…` with `<uuid:public_id>`; they're members-only (`Circle.objects.for_member()`, a subquery so `Count` annotations stay right), non-members get 404, and owner-only views filter `owner=request.user`. The owner can't leave; removing a member or deleting a circle never touches outing invitations. `circle_outing_create` = `OutingForm` + `CircleOutingOptionsForm` (prefix `circle`: members, ideas, `mark_ideas_done`) → `meetups.finish_circle_outing()`. `OutingForm(user=)` offers a `circle` field (your circles + the current one); omitting it from a POST keeps the current value.
- **Auto-include new circle members** (`Outing.auto_invite_circle_members`, opt-out; on by default from a circle, forced off without a circle; `OutingForm` only changes it when the hidden `auto_invite_field_shown` marker is posted). accepting (`accept_circle_invitation()`, actor = inviter) → `auto_invite_new_circle_members()` invites the newcomer to the circle's **active, upcoming, not completed** opted-in outings whose organizer is still a member, skipping the owner, invitees and `Outing.excluded_members`; approves their pending join request and sends `INVITED`. `remove_member` adds to `excluded_members` (stays removed); `invite_member` and an approved join request lift it. Leaving a circle never changes outing access. See `docs/2026-12-11-auto-invite-and-email-login.md`.
- Notification kinds `CIRCLE_INVITED`, `CIRCLE_JOINED` (owner, on accept; decline is silent), legacy `CIRCLE_ADDED`. Tests: `test_next_meetup`, `test_circles` (`CIRCLE_ROUTES` matrix: add every new circle route), `test_auto_invite` (`add_to_circle()` invites then accepts), `test_circle_invitations`.

## RSVP deadline & outing chat (details: `docs/2026-12-11-rsvp-deadline-and-event-chat.md`)

- **`Outing.rsvp_deadline`** (nullable `DateField`, inclusive). `rsvp_closed` = deadline < today; `accepts_join_requests` = public ∧ active ∧ not closed (templates use it for "Request to join"). `forms.check_rsvp_deadline()` (no past date unless unchanged on edit) and `check_rsvp_before_outing()` (≤ `proposed_date`) serve `OutingForm` and `NextMeetupForm` (starts **blank**, never carried over). `join_outing` refuses *new* requests once closed; invites and reviewing pending requests still work. Lists use `_rsvp_badge.html` (open / `rsvp_closes_soon` marigold / closed) and cards gate "Request to join" on `accepts_join_requests`. `send_outing_reminders` sends `RSVP_CLOSING` once (`rsvp_reminder_sent_at`, cleared when the deadline changes) to organizer + participants of public outings closing tomorrow.
- **`OutingMessage`** (`outing.chat_messages`, CASCADE, body ≤ 1000). Every chat view uses `plannable_by(user)` → **404 for everyone else, anonymous included** (no login redirect); the card shows only when `can_plan`. Routes: `outing_chat_messages` (GET; `?after=<id>` or `?before=<id>`, ≤ `CHAT_PAGE_SIZE`=50, `has_more`/`has_older`; `&oldest=<id>` adds `live_ids`/`live_from` so tabs drop deletions; 400 on bad cursors), `outing_chat_send` (POST; 201/400, **409 if archived**, **429** + `Retry-After` past `RATE_LIMIT_MESSAGES`=10 per 60 s per user, counted in the DB), `outing_chat_delete` (author or organizer). `OutingChatRead.last_read_id` moves forward only (page view, `after` polls; never writes when idle); `chat.annotate_unread_chat()` gives cards/circle rows `unread_chat_count` (0 unless participant). `Accept: application/json` → JSON (`Cache-Control: private, no-store`, each message with server-rendered `html` from `_chat_message.html`: viewer-relative bubbles, `is-mine` right/lichen without avatar, others left with avatar + name); otherwise redirect to `#chat`. No notifications per message. Tests: `test_rsvp_deadline`, `test_rsvp_followups`, `test_event_chat`, `test_chat_polish`.

## Permission model (keep it centralised)

Always use these helpers. Don't hand-write `Q(owner=…) | Q(invited_members=…)` in views.

| Helper (`outings/models.py`) | Meaning |
|---|---|
| `Outing.objects.visible_to(user)` | public ∪ owned ∪ invited (anonymous users see only public) |
| `Outing.objects.participating(user)` | owned ∪ invited ∪ approved join request |
| `Outing.objects.plannable_by(user)` | participating ∩ visible_to: who may suggest, vote, rank, comment, chat, see Memories |
| `outing.can_view(user)` / `outing.can_plan(user)` / `outing.is_participant(user)` / `outing.is_owner(user)` | per-instance versions |
| `outing.participants()` | owner first, then members, deduplicated |
| `friends_of(user)` / `are_friends(a, b)` | accepted friendships, either direction |

Rules:
- A private outing the user can't view returns **404**, never 403. The one exception is that anonymous users on `outing_detail` are sent to log in (see **Share links**). Owner-only views use `get_object_or_404(Outing, public_id=…, owner=request.user)`. Planning views (activity create, vote, rank, comment) filter through `plannable_by()`, so an approved member of an outing that later turned private is locked out too. `join_outing` accepts only `visibility=PUBLIC`. `test_public_ids.py` holds the direct-URL matrix: add every new outing endpoint to `OUTING_ROUTES` (and to `ANONYMOUS_404_ROUTES` if it 404s anonymous users).
- Every mutation view uses `@login_required` and `@require_POST`, except form views that need GET.
- Redirects after POST may honour `next`, but only through `safe_next()`. `notification_open` accepts only a stored site-relative URL.
- **Archived outings are read-only.** Use `archived_redirect(request, outing)` at the top of planning views: activity create, vote, rank, comment, and adding or captioning Memories.
- Comments, chat and Memories are shown only to participants. Profiles, friends, and notifications need login.

## Domain rules

- **Status:** `Outing.PLANNED/CONFIRMED/COMPLETED`. Check `outing.status_error(status)` before setting it, because `completed` requires the outing to have started. Owners change status in the edit form or through `outing_set_status`, and every change notifies participants.
- **Archive:** `archived_at` is set by `outing_archive`, which works only when `can_archive()` (the outing is past or completed), or by `archive_past_outings`. `.active()` and `.archived()` filter on it. The list shows only active outings by default (`?show=archived|all`). The map excludes archived outings.
- **Voting** depends on `Outing.voting_mode`:
  - `single`: one vote per outing. `vote_activity` deletes the previous vote inside `transaction.atomic()`.
  - `multiple`: each activity toggles independently.
  - `ranked`: `rank_activities` replaces the user's whole ballot. `parse_ranking()` accepts ranks 1..min(`MAX_RANK`=3, n) with no duplicates, and a blank ballot withdraws. The score is Borda: 1st place earns `MAX_RANK` points, then one fewer per place, and plain votes count 1. `annotated_activities()` adds `vote_count`, `score`, `user_has_voted`, and `user_rank`.
  - Changing the voting mode clears all votes on that outing.
- **Join requests:** one per user per outing (DB constraint). Rejected users can't re-request. Inviting someone auto-approves their pending request. Removing a member deletes their approved request and their votes.
- **Friend search** (`/friends/?q=`): `search_terms()` splits the query and drops a leading `@`. `member_search_filter(terms, prefix="")` requires every word to match `icontains` on username, profile `display_name`, `first_name` or `last_name`. **Never email**, which is private.
  - The query filters your friends list. `search_members(viewer, q)` lists other active members, excluding the viewer, with at least `MEMBER_SEARCH_MIN_LENGTH`=2 characters and at most 20 results, ranked exact username, then the same name in other capitals, then prefix, then alphabetical.
  - Each result's state (`none`/`sent`/`received`/`friends`) picks Add friend, Request sent or Accept request. The buttons post to `friend_request_send` with `next` set to the search URL.
  - On SQLite, `icontains` folds case for ASCII only, so "émile" won't match "ÉMILE". Postgres and MySQL fold Unicode.
- **Add by username:** Django usernames are case-sensitive, so `ADAPTER` and `adapter` can both exist. `FriendRequestForm` prefers the exact username, then a *unique* `iexact` match among active users. If it's ambiguous, it gives a validation error rather than `MultipleObjectsReturned` (a 500).
- **Friends:** a `Friendship` row is stored once per pair (`from_user` → `to_user`, PENDING or ACCEPTED). Sending a request back to someone who already asked you accepts theirs. Declining or cancelling deletes the row. DB constraints block duplicates and self-friendship. `InviteMemberForm(outing=…, inviter=…)` offers friends who aren't members yet as checkboxes. Its `cleaned_data["invitees"]` merges those with the username field.
- Use model constants (`Outing.PUBLIC`, `JoinRequest.APPROVED`, `Notification.INVITED`, …), not string literals, in Python.

## Notifications (`outings/notifications.py`)

- Create notifications only with `notify(recipients, kind, message, actor=…, outing=…, url=…)`, where `message` is `notice("%(name)s joined %(circle)s.", name=…)` or `notice_plural(…)` (literal msgid; wrap a translatable word in `Term("Planned")`, a date in `Day(date, "D j M")`). It's stored in `message_data` and rendered in the **reader's** language: show `notification.text`, never `.message`. Emails use `Profile.language`. It skips the actor and duplicate recipients and uses `bulk_create`. Call it inside the same `transaction.atomic()` as the change it reports.
- Events: invites, join requests and decisions, new activities, comments, status changes, reminders, friend requests and acceptances. Email goes out only when `NOTIFICATION_EMAILS_ENABLED` is set **and** the recipient opted in on their `Profile` **and** has an email address. It is sent on commit, and failures are logged rather than raised. The navbar badge uses the lazy `unread_notification_count` from the context processor, so the query runs only when a template renders it.

## Start time, reminders and calendar

- `start_time` is optional; `starts_at` is aware in `TIME_ZONE` (midnight without a time); `reminder_minutes` comes from `Outing.REMINDER_CHOICES`. `send_outing_reminders` notifies participants once (`reminder_sent_at`) when `reminder_due()` is true. `OutingForm.save()` resets `reminder_sent_at` when the date, time, or reminder changes.
- `/<public_id>/calendar.ics` follows the detail page's `can_view` and 404 rules, also returns 404 when there's no date, and sends `Cache-Control: private, no-store`.
- `build_outing_ics()` writes RFC 5545 by hand (`UID:outing-<public_id>@host`, CRLF, 75-octet folding, TEXT escaping). No time → all-day (`DTSTART;VALUE=DATE`, exclusive `DTEND`); with a time → **floating** local time, 2 h (multi-day: to midnight after the last day). Adds `STATUS` and a reminder `VALARM`.

## Media and uploads

- **Banner vs. Memories** (`docs/2026-12-13-shared-memories-gallery.md`): `banner_image` is the only image on the create/edit forms and the only cover (cards, detail page). `OutingImage` (`uploaded_by`, SET_NULL) is the shared album on the detail page (`_memories.html`, `#memories`). Never show its photos outside `can_plan`.
- **Unlock is computed, never stored:** `outing.memories_unlocked` = COMPLETED or `is_past` (last day < today). Going back to Planned or moving the date only stops uploads; **never delete photos on a status or date change**. Routes (POST, 404 unless `plannable_by`): `outing_memory_add` (`can_add_memories`: unlocked, not archived), `outing_memory_caption`/`_delete` (`photo.can_manage`: uploader or organizer; delete also works while locked or archived).
- Files: `media/outing_banners/`; `media/outing_images/<outing_id>/<uuid>.<ext>` plus `<uuid>_thumb.<ext>`. Limits: 5 MB, jpg/jpeg/png/gif/webp, `MEMORIES_PER_UPLOAD` = 10 at once, `MEMORIES_MAX_PER_OUTING` in all (rechecked under a lock in `add_memories()`). Validation lives in `forms.py` (`MemoryUploadForm`).
- After validation, `optimise_or_error()` → `images.optimise_upload()` applies EXIF orientation, **re-encodes without metadata** (removing GPS), and caps the longest side at 2048 px. Animated GIF and WebP files are kept as they are.
- `add_memories()` calls `OutingImage.generate_thumbnail()` (480 px); templates use `photo.thumbnail_url` (falls back to the full image). `alt_text` holds the caption; `position` is upload order.
- File deletion always goes through `delete_files_on_commit()` (`media_files()` includes thumbnails; empty photo folders are removed). FilePond runs with `storeAsFile: true`, so files travel in the normal multipart POST. Initialisation is in `base.html`.

## Meeting location, maps and geocoding

- `Outing.location` is free text (max 500 characters): a place name, `lat, lng`, a Google, Apple, or OSM link, `maps.app.goo.gl`, `geo:`, or any http(s) link. `outing.map_location` returns a parsed `MapLocation` (kinds: place, coordinates, google_maps, short_link, link). Templates use only its properties (`label`, `embed_url`, `directions_url`, …), so never build map URLs in templates or views.
- Parsing does **no network I/O**. The only two network calls run **once at save time** inside `Outing.sync_location_data()`, never from views or templates: `resolve_short_link()` (https, allow-listed hosts, ≤3 manual redirects, never reads the body) and `geocoding.geocode()` (only when `GEOCODING_ENABLED`, `kind == "place"` without coordinates; one request, size-capped JSON, range-checked).
- Derived fields are `resolved_location_url`, `latitude`, `longitude`, and `coordinates_source` (`""`, `parsed`, or `geocoded`). `OutingForm.save()`, `OutingAdmin.save_model()`, and `sync_outing_locations` set them, syncing only when the location changed or a short link is still unresolved.
  - Statuses: `empty`, `parsed`, `resolved`, `unresolved`, `skipped`, `geocoded`, `not_found` (the last two failures show a message). `sync_outing_locations` never wipes geocoded coordinates, and with `--geocode` it sleeps 1 s between lookups (Nominatim's policy).
- `validate_location` allows only the `http`, `https`, and `geo` schemes. The map page `/map/` shows `visible_to().active().upcoming().with_coordinates()` with Leaflet and OSM tiles. Popups are built with `textContent`, and geocoded pins are labelled "approximate". The tile layer needs `referrerPolicy: "strict-origin-when-cross-origin"`.

## Search and filters

- `OutingFilterForm` reads GET parameters: `q`, `place`, `activity`, `date_from`, `date_to`, `status`, `visibility`, and `show`. Invalid values are dropped, never errors. Always bind it to `request.GET`, even when empty. `.filter(qs, user)` uses the queryset helpers `search()` (title, description, location, or activity name via `Exists`), `at_place()`, `with_activity()`, and `in_date_range()`. The date range is an overlap test on `Coalesce(end_date, proposed_date)`. Filtering applies on top of `visible_to()`, so search never reveals private outings.

## Forms

- `OutingForm` requires `proposed_date` at form level. The past-date check (date and `rsvp_deadline`) applies on create and when the value changes. `status` and `voting_mode` are optional in POST data and keep their current values when omitted.
- `ActivityForm(outing=…)`, `InviteMemberForm(outing=…, inviter=…)`, and `FriendRequestForm(user=…)` need those keyword arguments. `ProfileForm` also edits `user.email` (unique, see **Accounts**).

## Tests (`outings/tests/`)

- Base class: `helpers.MediaTestCase`. It gives each test its own temporary `MEDIA_ROOT` and creates the users `owner`, `friend`, and `stranger`, who get Profiles through the signal. Use `make_image()` and `future(days)`.
- **No internet:** `outings.maps._fetch_redirect` and `outings.geocoding._fetch_json` are patched to fail. To get a result, set `self.blocked_fetch.return_value` or `self.blocked_geocode.side_effect = None` plus `.return_value`. The real fetchers are tested only against a local `http.server`. Use `self.captureOnCommitCallbacks(execute=True)` when asserting file deletion or notification emails (`mail.outbox`).
- Files: `test_models`, `test_forms`, `test_views_access`, `test_flows`, `test_location`, `test_short_links`, `test_calendar`, `test_outing_map`, `test_settings_env`, `test_search_filters`, `test_geocoding`, `test_profiles_friends`, `test_status_reminders`, `test_images`, `test_engagement`, `test_share_links` (share card, `next`/session return, open redirects), `test_sharing` (QR golden hashes, QR access, email fallback), `test_friend_search`, `test_landing`, `test_password_reset`, `test_deployment` (mailer settings and `check --deploy` in subprocesses, Brevo, `send_test_email`, logging), `test_public_ids` (direct-URL matrix), `test_migrations_public_id`, `test_next_meetup`, `test_circles`, `test_auto_invite`, `test_email_login`, `test_rsvp_deadline`, `test_event_chat`, `test_circle_invitations`, `test_chat_polish`, `test_rsvp_followups`, `test_chat_bubbles`, `test_i18n`, `test_full_translation`, `test_memories`. Registration POSTs in tests must include `email`. Don't add an `outings/tests.py`.

## Translation (details: `docs/2026-12-13-full-system-translation.md`)

- **New text:** templates `{% translate %}` / `{% blocktranslate trimmed with … %}` (whole sentences, `count` + `{% plural %}`, never `|pluralize`); Python `_()` (lazy at import time), formatting **after** translating: `_("Hi %(name)s") % {…}`; scripts `olcText("key")` + an entry in `js_strings.py`; dates `|date:_("D, M j")`. Never name a throwaway `_` where gettext is imported. No raw `"` in translations (they land in attributes).
- **Workflow:** `update_translations` → fill in the empty `msgstr` in **both** `.po` files → `compile_translations` → commit `.po` + `.mo`. Glossary: outing = Acara / 出游, circle = Bulatan / 圈子, friend = Rakan / 好友; informal *anda* / 你. Never translate user content or the brand.
- **Choice:** cookie (1 year) → Accept-Language → `en`. `switch_language` also saves `Profile.language`; at login the cookie wins, else the profile sets it.
- **Tests:** `test_i18n` (catalogs complete, no unused, `.mo` current) and `test_full_translation` (its pseudo-locale crawl fails on hardcoded English: add new pages to it).

## UI layer (see `docs/2026-12-05-ui-polish-ralph-loop.md`, iteration 4 = frontend-design audit)

- **Tokens:** `app.css` `:root` defines the palette and maps it onto Bootstrap's `--bs-*` variables. Put new styles in `app.css` using the tokens: no inline styles, no new colours, no Sass.
  - Palette: pine `#173b2f` (ink), fern `#2f6b4f` (`--olc-brand`, actions), lichen `#e6efe6`, fog `#f2f4f1` (page), berry `#b4384f` (danger and counts), and **marigold `#f2b33d`** (`--olc-accent`), used only for "what matters now". Use `--olc-accent-ink` for marigold text.
- **Type:** Bricolage Grotesque Variable (Fontsource `wdth.css` on jsDelivr, loaded in `base.html`). Body at normal width. Headings use `--olc-heading-stretch` (84%), and `.page-title`, the hero and the brand use `--olc-display-stretch` (76%) at weight 800.
- **Identity rules (anti-slop):** No gradients as decoration, no purple, no all-caps labels, no `A · B` meta strings, no monospace, and no ✨ icons. Numbers only for real sequences. Depth comes from borders: `--olc-shadow*` are `none`, and only menus, toasts and sticky bars use `--olc-shadow-lg`. Radius steps down with hierarchy (14, 10 and 8 px, with round pills). No hover lifts. Placeholder covers are `.cover-placeholder.cover-tone-{0..4}`: flat tones under the contour SVG. The page background is **solid fog everywhere**. The only texture outside the pine panels is the signed-out hero's `.hero-texture` (see **Landing**).
- **Icons and avatars:** `{% icon "pin" 16 "class" %}` renders an inline SVG from `ICONS` in `outings_extras.py` (including `share`, `qr` and `mail`). Icons are decorative (`aria-hidden`), so always pair them with text. `{% avatar user "xs|sm|md|lg|xl" %}` renders initials, with the hue picked by user from `AVATAR_HUES` (palette hues only). Never use emoji as icons.
- **Components:** `.surface`/`-body`/`-head` (cards), `.page-header`/`.page-title`/`.page-subtitle`, `.pill` (`-public`, `-private`, `-planned`, `-confirmed`, `-completed`, `-archived`, `-member`, `-pending`, `-leading`, `-muted`), `.side-title` + `.count-soft`, `.row-list` + `.row-actions`, `.empty-state`/`.empty-icon`, `.form-section` + sticky `.form-actions`, `.choice-card`/`.check-card`, `.facts`, and `.auth-shell`/`.auth-card` for every account page.
- **Buttons:** one `btn-primary` per area, `btn-light` for secondary actions, and `btn-ghost` for tertiary ones. Destructive actions go in an overflow menu, a footer, or a modal, never next to the main action. **Pages:** back links are `btn-ghost btn-sm` + `arrow-left`; messages are a toast stack in `base.html`; `scroll-padding-top` clears the sticky header.
- **Header & i18n** (`docs/2026-12-11-chat-polish-and-i18n.md`): navbar collapses below **lg**; it must stay one row (0 overflow) at 320–1400 px in en/ms/zh-hans, so re-measure after adding nav items or long labels. Signed-out phones move Log in (<576) and Sign up (<380) into the menu. Circles uses `{% icon "circles" %}`. `LocaleMiddleware` + POST `set_language` (cookie, then Accept-Language, then `en`; no URL prefixes); the globe switcher's `next` is `{% language_return_path %}` (drops external `next`). See **Translation**.
- **`app.js` hooks (no-JS fallback is mandatory):** `data-busy-text`, `data-confirm`, `data-copy-target` (+ `data-copied-text`, `[data-copy-status]`; button `hidden`), `data-native-share` (+ `[data-share-fallback]`; button `hidden`), `data-qr-image`/`-fallback`/`-downloads`/`-hint`, `data-autosubmit`, `data-autodismiss`, `data-memory-open` (Memories viewer), hook 10 `[data-chat]` (polls every `data-poll-seconds`, paused while `document.hidden`; dedupes by `data-message-id`; prunes via `live_ids` only within `[live_from, last_id]`; "Load older" keeps scroll; forms are `data-no-busy`). Hooks 7 and 8 share `copyText()`/`announce()`. Password Show/Hide is `_password_toggle.html` (`data-toggle-password`).
- **View context added for the UI:** `top_score` (vote meter), `pinned_only` on map points (show "Pinned location", not raw coordinates), `has_friends` (invite copy), and on the list `is_filtered` / `show_landing_hero` (see **Landing**).
- **Landing (`outing_list`, see `docs/2026-12-09-landing-hero-and-signed-in-list.md`):**
  - `is_filtered` is true for a search, Public/Private, or any advanced filter. "Mine" is a view, not a filter. It drives "match your filters" and the no-match empty state.
  - `show_landing_hero` = signed out, not filtered, and on the "All" view. **Members never see the hero:** they get the `<h1>` header (`data-testid="list-header"`) and then the filter bar.
  - **One `<h1>` per page.** Beside the hero, the directory heading is `<h2 class="page-title">Public outings</h2>`. Under the hero the empty state is text only, because the hero already has Create an account.
  - **Hero:** `.hero.hero-band` is a lichen band (1px border, 14 px radius) around the pine `.hero-panel` (10 px). `.hero-texture` (`aria-hidden`) is a fern fill masked by `contours-hero.svg` and feathered by a radial-gradient *mask* (gradients only as masks, never visible fills); it's `display: none` outside `@supports (mask-image)` and under `forced-colors`. The lead uses `--olc-text` (muted dips to 4.38:1 over the contours). `.hero-actions` buttons go full width below 576 px.
- **Tests:** the tests rely on visible strings and `data-testid` attributes (`photo-caption`, `archived-notice`, `ics-link`, `start-time`, `card-location`, the `Meeting place:` hidden label, `Rank choices`, `Organizer tools`, and so on). Grep `outings/tests` before renaming any copy.
- **Visual verification:** run a demo server against a scratch `DATABASES`/`MEDIA_ROOT`, take Playwright screenshots at 1280 and 390 px, and check `scrollWidth - clientWidth == 0`. Turn off the browser cache, because `app.css` is not hashed in dev.

## Conventions

- Function-based views, Bootstrap 5 markup, and Django messages for feedback (`MESSAGE_TAGS` maps error to `danger`). Templates extend `outings/base.html` and use `{% load outings_extras %}` for `|display_name`. After model changes, run `makemigrations`. Write migrations by hand when Django would prompt (see 0011), and use a data migration for backfills (see 0015, which creates profiles, and 0016–0019 for adding a unique field to existing rows). Back up `db.sqlite3` before migrating.

## Next Steps

- **Deploy follow-ups:** switch to `CompressedManifestStaticFilesStorage` for cache-busting, which needs a test-time storage override. Self-host the Bootstrap, FilePond and Leaflet CDN files. Give banner uploads random names (`/media/` is public by URL).
- **Dark mode:** a `[data-bs-theme=dark]` block (pine surfaces, lichen text, marigold unchanged). **Font:** vendor the Bricolage `wdth` woff2 files into `static/`.
- **Circles next:** co-organizers, a feed, recurring cadence, bucket-list ideas in plan-next. **i18n next:** native-speaker review of both catalogs, keep typed input when switching language mid-form. **Chat/circles next:** group consecutive messages by author, invite expiry/resend cooldown, navbar counts for circle invites and unread chat, shared-cache rate limiter when scaling out. **Inline voting** via `fetch` + partials (reuse the chat pattern). **Ordering:** past after upcoming, pagination.
- **Mobile filter bar:** fold the wrapping Search button into the field at 390 px. **A11y/browser tests:** axe/Lighthouse every page; turn the Playwright checks into a smoke suite. **Accounts:** email verification, rate-limited login and reset requests, a report of legacy duplicate emails. **Roadmap:** `PLAN.md` → *Future Roadmap*.
