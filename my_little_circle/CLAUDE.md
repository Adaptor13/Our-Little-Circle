# CLAUDE.md — Our Little Circle

A Django 6.1 social-planning app. Members plan outings with privacy and membership rules, search and filter them, and track a status (planned, confirmed, completed) plus archiving. Each outing has an optional start time and reminder. Members suggest activities, comment on them, and vote in one of three styles (single, multiple, or ranked). Outings support banner and gallery uploads with thumbnails, captions, and reordering, plus a meeting location with a Google Maps preview and optional geocoding. Also included: `.ics` export, an upcoming-outings map, member profiles, friends, and in-app notifications with optional email.

## Commands (PowerShell, run from this folder)

```powershell
..\Scripts\python.exe manage.py runserver        # dev server at http://127.0.0.1:8000/
..\Scripts\python.exe manage.py test             # full suite (302 tests, no internet needed)
..\Scripts\python.exe manage.py check
..\Scripts\python.exe manage.py makemigrations --check --dry-run
..\Scripts\python.exe manage.py sync_outing_locations [--resolve-short-links] [--geocode]
..\Scripts\python.exe manage.py send_outing_reminders [--dry-run]     # schedule every ~5–15 min
..\Scripts\python.exe manage.py archive_past_outings [--days 30] [--dry-run]
..\Scripts\python.exe manage.py generate_thumbnails [--all]           # backfill gallery thumbnails
```

- The venv is the **parent** directory (`myworld/`): `..\Scripts\python.exe`, or activate it with `..\Scripts\Activate.ps1`.
- Dependencies are pinned in `requirements.txt` (Django 6.1.2, Pillow 13.0.0). There are deliberately no other runtime dependencies. Network code uses `urllib`.

## Config, secrets and git

- `settings.py` reads everything sensitive from the environment via `my_little_circle/env.py`, a dependency-free `.env` loader in which real environment variables win.
- Variables:
  - Django core: `DJANGO_DEBUG` (default **False**), `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, and `DJANGO_TIME_ZONE` (interprets start times and reminders).
  - Maps: `GOOGLE_MAPS_EMBED_API_KEY`, `SHORT_LINK_RESOLUTION_ENABLED`, and `SHORT_LINK_TIMEOUT_SECONDS`.
  - Geocoding: `GEOCODING_ENABLED` (default **False**), `GEOCODING_URL`, `GEOCODING_TIMEOUT_SECONDS`, and `GEOCODING_USER_AGENT`.
  - Email: `NOTIFICATION_EMAILS_ENABLED` (default **False**), `DEFAULT_FROM_EMAIL`, and `SITE_URL`.
  - `.env.example` documents them all.
- `get_secret_key()` returns a dev-only key when DEBUG is on and no key is set. When DEBUG is off it **refuses** a missing key, a key shorter than 50 characters, or a `django-insecure-…` key.
- Never hardcode secrets, never commit `.env`, and never print the key. Add new settings to `.env.example` with an empty or safe placeholder.
- The git root is `myworld/`, which is also the venv. The root `.gitignore` starts with `/*` and then lists back in only `my_little_circle/`, `README.md`, and `.gitignore`. `my_little_circle/.gitignore` ignores `.env`, the DB, `media/`, caches, and IDE files. `test_settings_env.py` checks tracked ∪ would-be-staged files. Don't commit unless asked.
- **Encoding:** source files are UTF-8 without a BOM. Don't rewrite them with Windows PowerShell 5.1 `Get-Content`/`Set-Content`, which garbles `“ ” ’`. Use the Edit tool or Python.

## Layout

- `my_little_circle/` holds settings (including the `outings.context_processors.notifications` processor) and the root URLconf.
- `outings/` is the only app. Besides the standard files it has these modules:
  - `maps.py` parses locations and resolves short links.
  - `geocoding.py` handles optional place-name lookup.
  - `images.py` resizes uploads, strips EXIF, and makes thumbnails.
  - `notifications.py` provides `notify()`.
  - `calendar.py` builds `.ics` files.
  - `signals.py` auto-creates a Profile for each new user.
  - `templatetags/outings_extras.py` provides `|display_name` and `|get_item`.
  - `management/commands/` holds the commands above.
- `templates/registration/` holds the login and register pages. Partials `_status_badge.html`, `_vote_tally.html`, `_list_vote_button.html`, and `_meeting_place.html` are shared between pages.
- `docs/YYYY-MM-DD-*.md` are dated decision logs. Add a new one for significant changes.

## Permission model (keep it centralised)

Always use these helpers. Don't hand-write `Q(owner=…) | Q(invited_members=…)` in views.

| Helper (`outings/models.py`) | Meaning |
|---|---|
| `Outing.objects.visible_to(user)` | public ∪ owned ∪ invited (anonymous users see only public) |
| `Outing.objects.participating(user)` | owned ∪ invited ∪ approved join request |
| `outing.can_view(user)` / `outing.is_participant(user)` / `outing.is_owner(user)` | per-instance versions |
| `outing.participants()` | owner first, then members, deduplicated |
| `friends_of(user)` / `are_friends(a, b)` | accepted friendships, either direction |

Rules:
- A private outing the user can't view returns **404**, never 403. Owner-only views use `get_object_or_404(Outing, pk=…, owner=request.user)`. Participant-only views filter through `participating()`.
- Every mutation view uses `@login_required` and `@require_POST`, except form views that need GET.
- Redirects after POST may honour `next`, but only through `safe_next()`. `notification_open` accepts only a stored site-relative URL.
- **Archived outings are read-only.** Use `archived_redirect(request, outing)` at the top of planning views: activity create, vote, rank, and comment.
- Comments are shown only to participants. Profiles, friends, and notifications need login.

## Domain rules

- **Status:** `Outing.PLANNED/CONFIRMED/COMPLETED`. Check `outing.status_error(status)` before setting it, because `completed` requires the outing to have started. Owners change status in the edit form or through `outing_set_status`, and every change notifies participants.
- **Archive:** `archived_at` is set by `outing_archive`, which works only when `can_archive()` (the outing is past or completed), or by `archive_past_outings`. `.active()` and `.archived()` filter on it. The list shows only active outings by default (`?show=archived|all`). The map excludes archived outings.
- **Voting** depends on `Outing.voting_mode`:
  - `single`: one vote per outing. `vote_activity` deletes the previous vote inside `transaction.atomic()`.
  - `multiple`: each activity toggles independently.
  - `ranked`: `rank_activities` replaces the user's whole ballot. `parse_ranking()` accepts ranks 1..min(`MAX_RANK`=3, n) with no duplicates, and a blank ballot withdraws. The score is Borda: 1st place earns `MAX_RANK` points, then one fewer per place, and plain votes count 1. `annotated_activities()` adds `vote_count`, `score`, `user_has_voted`, and `user_rank`.
  - Changing the voting mode clears all votes on that outing.
- **Join requests:** one per user per outing (DB constraint). Rejected users can't re-request. Inviting someone auto-approves their pending request. Removing a member deletes their approved request and their votes.
- **Friends:** a `Friendship` row is stored once per pair (`from_user` → `to_user`, PENDING or ACCEPTED). Sending a request back to someone who already asked you accepts theirs. Declining or cancelling deletes the row. DB constraints block duplicates and self-friendship. `InviteMemberForm(outing=…, inviter=…)` offers friends who aren't members yet as checkboxes. Its `cleaned_data["invitees"]` merges those with the username field.
- Use model constants (`Outing.PUBLIC`, `JoinRequest.APPROVED`, `Notification.INVITED`, …), not string literals, in Python.

## Notifications (`outings/notifications.py`)

- Create notifications only with `notify(recipients, kind, message, actor=…, outing=…, url=…)`. It skips the actor and duplicate recipients and uses `bulk_create`. Call it inside the same `transaction.atomic()` as the change it reports.
- Events: invites, join requests and decisions, new activities, comments, status changes, reminders (from `send_outing_reminders`), and friend requests and acceptances.
- Email goes out only when `NOTIFICATION_EMAILS_ENABLED` is set **and** the recipient opted in on their `Profile` **and** has an email address. It is sent on commit, and failures are logged rather than raised.
- The navbar badge uses the lazy `unread_notification_count` from the context processor, so the query runs only when a template renders it.

## Start time, reminders and calendar

- `start_time` is optional. `starts_at` gives an aware datetime in `TIME_ZONE`, using midnight when there's no start time. `reminder_minutes` is chosen from `Outing.REMINDER_CHOICES`.
- `send_outing_reminders` notifies participants once (`reminder_sent_at`) when `reminder_due()` is true. `OutingForm.save()` resets `reminder_sent_at` when the date, time, or reminder changes.
- `/<id>/calendar.ics` follows the detail page's `can_view` and 404 rules, also returns 404 when there's no date, and sends `Cache-Control: private, no-store`.
- `build_outing_ics()` writes RFC 5545 by hand: CRLF line endings, folding at 75 octets, and TEXT escaping.
  - Without a time, the event is all-day (`DTSTART;VALUE=DATE` with an exclusive `DTEND`).
  - With a time, it uses **floating** local time with a 2-hour duration, or runs to midnight after the last day for multi-day outings.
  - It adds `STATUS` and a `VALARM` for the reminder.

## Media and uploads

- Banners go to `media/outing_banners/`. Gallery photos go to `media/outing_images/<outing_id>/<uuid>.<ext>`, with thumbnails stored next to them as `<uuid>_thumb.<ext>`.
- Limits: 5 MB, jpg/jpeg/png/gif/webp only, and at most `Outing.MAX_GALLERY_IMAGES = 5` photos. Validation lives in `forms.py`.
- After validation, `optimise_or_error()` → `images.optimise_upload()` applies EXIF orientation, **re-encodes without metadata** (removing GPS), and caps the longest side at 2048 px. Animated GIF and WebP files are kept as they are.
- `save_gallery_images()` calls `OutingImage.generate_thumbnail()` (480 px). Templates use `photo.thumbnail_url`, which falls back to the full image.
- `alt_text` holds the caption. `outing_gallery_update` saves `alt_text-<id>` and `position-<id>`, sorts the photos, and renumbers them from 0. The edit page adds native HTML drag-and-drop, which rewrites the number inputs, so it also works without JS.
- File deletion always goes through `delete_files_on_commit()`, and `media_files()` includes thumbnails. Empty gallery folders are removed.
- FilePond runs with `storeAsFile: true`, so files travel in the normal multipart POST. Initialisation is in `base.html`.

## Meeting location, maps and geocoding

- `Outing.location` is free text (max 500 characters): a place name, `lat, lng`, a Google, Apple, or OSM link, `maps.app.goo.gl`, `geo:`, or any http(s) link. `outing.map_location` returns a parsed `MapLocation` (kinds: place, coordinates, google_maps, short_link, link). Templates use only its properties (`label`, `embed_url`, `directions_url`, …), so never build map URLs in templates or views.
- Parsing does **no network I/O**. There are only two network calls, and both run **once at save time** inside `Outing.sync_location_data()`:
  - `resolve_short_link()`: https only, allow-listed hosts, up to 3 manual redirects, never reads the body.
  - `geocoding.geocode()`: only when `GEOCODING_ENABLED`, only for `kind == "place"` with no coordinates, https URL from settings, one request, size-capped JSON response, results range-checked.
  - Never call either from views or templates.
- Derived fields are `resolved_location_url`, `latitude`, `longitude`, and `coordinates_source` (`""`, `parsed`, or `geocoded`). `OutingForm.save()`, `OutingAdmin.save_model()`, and `sync_outing_locations` set them, syncing only when the location changed or a short link is still unresolved.
  - `sync_location_data()` statuses: `empty`, `parsed`, `resolved`, `unresolved`, `skipped`, `geocoded`, and `not_found`.
  - `unresolved` and `not_found` show a message.
  - `sync_outing_locations` never wipes geocoded coordinates, and with `--geocode` it sleeps 1 s between lookups (Nominatim's policy).
- `validate_location` allows only the `http`, `https`, and `geo` schemes. The map page `/map/` shows `visible_to().active().upcoming().with_coordinates()` with Leaflet and OSM tiles. Popups are built with `textContent`, and geocoded pins are labelled "approximate". The tile layer needs `referrerPolicy: "strict-origin-when-cross-origin"`.

## Search and filters

- `OutingFilterForm` reads GET parameters: `q`, `place`, `activity`, `date_from`, `date_to`, `status`, `visibility`, and `show`. Invalid values are dropped, never errors. Always bind it to `request.GET`, even when empty.
- `.filter(qs, user)` uses the queryset helpers `search()` (title, description, location, or activity name via `Exists`), `at_place()`, `with_activity()`, and `in_date_range()`. The date range is an overlap test on `Coalesce(end_date, proposed_date)`. Filtering applies on top of `visible_to()`, so search never reveals private outings.

## Forms

- `OutingForm` requires `proposed_date` at form level. The past-date check applies on create and when the date changes. `status` and `voting_mode` are optional in POST data and keep their current values when omitted.
- `ActivityForm(outing=…)`, `InviteMemberForm(outing=…, inviter=…)`, and `FriendRequestForm(user=…)` need those keyword arguments. `ProfileForm` also edits `user.email`.

## Tests (`outings/tests/`)

- Base class: `helpers.MediaTestCase`. It gives each test its own temporary `MEDIA_ROOT` and creates the users `owner`, `friend`, and `stranger`, who get Profiles through the signal. Use `make_image()` and `future(days)`.
- **No internet:** `outings.maps._fetch_redirect` and `outings.geocoding._fetch_json` are patched to fail. To get a result, set `self.blocked_fetch.return_value` or `self.blocked_geocode.side_effect = None` plus `.return_value`. The real fetchers are tested only against a local `http.server`.
- Use `self.captureOnCommitCallbacks(execute=True)` when asserting file deletion or notification emails (`mail.outbox`).
- Files:
  - Existing: `test_models`, `test_forms`, `test_views_access`, `test_flows`, `test_location`, `test_short_links`, `test_calendar`, `test_outing_map`, and `test_settings_env`.
  - New: `test_search_filters`, `test_geocoding`, `test_profiles_friends`, `test_status_reminders`, `test_images`, and `test_engagement` (notifications, comments, and voting modes).
  - Don't add an `outings/tests.py`.

## Conventions

- Function-based views, Bootstrap 5 markup, and Django messages for feedback (`MESSAGE_TAGS` maps error to `danger`). Templates extend `outings/base.html` and use `{% load outings_extras %}` for `|display_name`.
- After model changes, run `makemigrations`. Write migrations by hand when Django would prompt (see 0011), and use a data migration for backfills (see 0015, which creates profiles). Back up `db.sqlite3` before migrating.
