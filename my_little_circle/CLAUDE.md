# CLAUDE.md — Our Little Circle

A Django 6.1 social-planning app. Members plan outings with privacy and membership rules, search and filter them, and track a status (planned, confirmed, completed) plus archiving. Each outing has an optional start time and reminder. Members suggest activities, comment on them, and vote in one of three styles (single, multiple, or ranked). Outings support banner and gallery uploads with thumbnails, captions, and reordering, plus a meeting location with a Google Maps preview and optional geocoding. Also included: `.ics` export, an upcoming-outings map, member profiles, friends, and in-app notifications with optional email. The UI is a custom design system layered on Bootstrap 5, with a park-day identity (see **UI layer**).

## Commands (PowerShell, run from this folder)

```powershell
..\Scripts\python.exe manage.py runserver        # dev server at http://127.0.0.1:8000/
..\Scripts\python.exe manage.py test             # full suite (466 tests, no internet needed)
..\Scripts\python.exe manage.py check
..\Scripts\python.exe manage.py makemigrations --check --dry-run
..\Scripts\python.exe manage.py sync_outing_locations [--resolve-short-links] [--geocode]
..\Scripts\python.exe manage.py send_outing_reminders [--dry-run]     # schedule every ~5–15 min
..\Scripts\python.exe manage.py archive_past_outings [--days 30] [--dry-run]
..\Scripts\python.exe manage.py generate_thumbnails [--all]           # backfill gallery thumbnails
..\Scripts\python.exe manage.py send_test_email you@example.com      # check the configured mailer
```

- The venv is the **parent** directory (`myworld/`): `..\Scripts\python.exe`, or activate it with `..\Scripts\Activate.ps1`.
- Dependencies are pinned in `requirements.txt` (Django 6.1.2, Pillow 13.0.0, WhiteNoise 6.12.0). Keep it that small. Network code uses `urllib`.

## Config, secrets and git

- `settings.py` reads everything sensitive from the environment via `my_little_circle/env.py`, a dependency-free `.env` loader in which real environment variables win.
- Variables:
  - Django core: `DJANGO_DEBUG` (default **False**), `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, and `DJANGO_TIME_ZONE` (interprets start times and reminders).
  - Maps: `GOOGLE_MAPS_EMBED_API_KEY`, `SHORT_LINK_RESOLUTION_ENABLED`, and `SHORT_LINK_TIMEOUT_SECONDS`.
  - Geocoding: `GEOCODING_ENABLED` (default **False**), `GEOCODING_URL`, `GEOCODING_TIMEOUT_SECONDS`, and `GEOCODING_USER_AGENT`.
  - Email: `DJANGO_EMAIL_BACKEND` = `console` (empty) | `smtp` (`DJANGO_EMAIL_HOST/PORT/HOST_USER/HOST_PASSWORD/USE_TLS/USE_SSL`) | `brevo` (`BREVO_API_KEY`) or a dotted path; `DJANGO_EMAIL_TIMEOUT` (10 s), `DEFAULT_FROM_EMAIL`, `PASSWORD_RESET_TIMEOUT_HOURS` (24), `NOTIFICATION_EMAILS_ENABLED` (**False**), `SITE_URL`. `DJANGO_LOG_LEVEL` (WARNING).
  - Deploy: WhiteNoise right after `SecurityMiddleware`; `STATIC_ROOT` `staticfiles/` (`CompressedStaticFilesStorage`, git-ignored); HSTS via `DJANGO_SECURE_HSTS_SECONDS` (0). **Deploy/update guide: `docs/2026-12-09-pythonanywhere-deployment-update.md`.** PythonAnywhere's free tier has **no outbound SMTP**: use `brevo` there. `LOGGING` sends errors to stderr (the PA error log); `django` logs at ERROR so 404s stay quiet.
  - `env_bool(..., blank_is_default=True)` for on-by-default security switches (`DJANGO_SECURE_COOKIES`, `DJANGO_EMAIL_USE_TLS/SSL`), so a blank line can't weaken them.
  - `.env.example` documents them all.
- `get_secret_key()` returns a dev-only key when DEBUG is on and no key is set. When DEBUG is off it **refuses** a missing key, a key shorter than 50 characters, or a `django-insecure-…` key.
- Never hardcode secrets, never commit `.env`, and never print the key. Add new settings to `.env.example` with an empty or safe placeholder.
- The git root is `myworld/`, which is also the venv. The root `.gitignore` starts with `/*` and then lists back in only `my_little_circle/`, `README.md`, and `.gitignore`. `my_little_circle/.gitignore` ignores `.env`, the DB, `media/`, caches, and IDE files. `test_settings_env.py` checks tracked ∪ would-be-staged files. Don't commit unless asked.
- **Encoding:** source files are UTF-8 without a BOM. Don't rewrite them with Windows PowerShell 5.1 `Get-Content`/`Set-Content`, which garbles `“ ” ’`. Use the Edit tool or Python.

## Layout

- `my_little_circle/` holds settings (including the `outings.context_processors.notifications` processor) and the root URLconf.
- `outings/` is the only app. Extra modules: `maps.py` (location parsing, short links), `geocoding.py`, `images.py` (resize, strip EXIF, thumbnails), `notifications.py` (`notify()`), `calendar.py` (`.ics`), `qr.py` (dependency-free QR encoder, `to_svg()`/`to_png()`), `sharing.py` (share text, email fallback link), `mail.py` (console + Brevo mailers), `checks.py` (deploy checks), `signals.py` (auto Profile), `templatetags/outings_extras.py` (`|display_name`, `|get_item`, `|mod`, `{% icon %}`, `{% avatar %}`), `management/commands/`.
- `templates/registration/`: login, register, the four `password_reset_*.html` pages plus `password_reset_email.txt`/`_subject.txt`, and partials `_auth_brand.html`, `_password_toggle.html`. `templates/404.html` extends base; `500.html` is standalone (no context processors).
- Shared partials: `_status_badge`, `_vote_tally`, `_list_vote_button`, `_meeting_place`, `_gallery_carousel`. `outings/static/outings/` holds `css/app.css` (the design system), `js/app.js` (progressive enhancements), and `img/contours*.svg` (generated topographic artwork).
- `docs/YYYY-MM-DD-*.md` are dated decision logs. Add a new one for significant changes.

## Accounts, email and password reset (see `docs/2026-12-09-email-password-reset.md`)

- **Email:** `RegistrationForm` requires one; `ProfileForm` edits it (blank still allowed so old accounts can save). Both go through `clean_account_email()`: domain lower-cased, and **unique ignoring case** across accounts (auth.User has no constraint, and resets email every matching account). Email is private: never displayed, never searched.
- **Old accounts with no email** keep working; the outing list shows `needs_email` (`data-testid="add-email-nudge"`) linking to profile edit. No migration was needed.
- **Reset flow** (routed in the root URLconf *before* `auth.urls`, same URL names): `password_reset` (`CirclePasswordResetView`, `CirclePasswordResetForm`) → `password_reset_done` (FBV; shows `console-email-hint` when DEBUG + console mailer) → emailed link `password_reset_confirm` (`CirclePasswordResetConfirmView`, `CircleSetPasswordForm`, `validlink` false → "This link has expired") → `password_reset_complete` (from `auth.urls`). Login has a "Forgot your password?" link.
  - It never reveals whether an address exists (same done page). Django skips inactive users and unusable passwords. Links expire after `PASSWORD_RESET_TIMEOUT` (env hours) and on first use. The email includes the **username**, because login is by username.
  - Reset links use the request's host and scheme (`ALLOWED_HOSTS`, https behind the proxy), not `SITE_URL`.
- **Mailers (`outings/mail.py`):** `ReadableConsoleEmailBackend` (dev default; prints the decoded body so the link is copyable) and `BrevoEmailBackend` (HTTPS API via `_post_json`, urllib only; tests patch `outings.mail._post_json`, never the network). `send_test_email <addr>` reports real delivery errors; the reset page never does. Reset links are https when the request is secure **or** `SITE_URL` is https. Tests use locmem (`mail.outbox`).
- **Deploy checks (`outings/checks.py`, `check --deploy`):** E001 console mailer, E002 Brevo without key, W001 placeholder sender, W002 non-https `SITE_URL`, W003 host missing from `CSRF_TRUSTED_ORIGINS`, W004 SMTP without host/user. Expected leftovers: security W005/W008/W021 (Force HTTPS + shared parent domain).

## Outing URLs use `public_id` (UUID), never the pk

- `Outing.public_id` is a random `UUIDField(default=uuid.uuid4, editable=False, unique=True)`. Every outing route is `<uuid:public_id>` (`/<uuid>/`, `/outings/<uuid>/invite/`, …). Views look outings up with `public_id=public_id`. Build links with `outing.get_absolute_url()`, `{% url 'outing_detail' outing.public_id %}`, or `reverse(..., args=[outing.public_id])`. **Never put `outing.id`/`outing.pk` in a URL, query string (`?expanded=`), DOM id, map JSON, or `.ics` UID.**
- The integer `id` stays the primary key, so FKs, admin, and `media/outing_images/<id>/` folders are unchanged.
- Legacy integer URLs (`/12/`) 404 on purpose (a redirect would allow enumeration). Inner ids in outing URLs (`image_id`, `join_request_id`, `user_id`) and the activity, comment, notification and friend routes stay integers. Each is already scoped by an owner, participant or recipient filter.
- Migrations 0016–0018 add, backfill and then enforce `public_id` (Django's three-step recipe for adding a unique field to existing rows). 0019 rewrites stored `Notification.url` links from integer to UUID, and reverses cleanly. See `docs/2026-12-09-uuid-outing-urls-and-access-control.md`.

## Share links and returning after login

- Participants (owner, invited, approved) see a **Share this outing** card (`_share_link.html`) on the detail page. It holds a read-only field with `share_url` (`request.build_absolute_uri(outing.get_absolute_url())`, so https on PythonAnywhere) and a **Copy link** button. `app.js` hook 7 (`data-copy-target`, `data-copied-text`) uses `navigator.clipboard`, falling back to `execCommand("copy")` and then to selecting the text, and shows "Copied!" plus a `role=status` message. The button is `hidden` until JS runs: without JS, the field is the fallback. Private outings explain that only invited people can open the link.
- **The card has three controls, on purpose** (docs `2026-12-09-share-options-and-qr-code.md`, `…-share-card-cleanup-and-friend-search.md`): Copy link, one share action, the QR code. **Don't add per-app buttons**: the OS share sheet lists them.
  - **Share…** (`data-native-share`) is `hidden` until hook 8 confirms `navigator.share`/`canShare`, which also hides `[data-share-fallback]`. `AbortError` is silent; other failures copy the link via `copyText()` and announce it.
  - **Email link** (`sharing.email_share_href()`) is the single no-share-sheet/no-JS fallback. Never build share URLs in templates.
  - **QR code:** `<details>` with a lazy `<img>` of `outing_qr_svg` and PNG/SVG downloads (`?download=1`); hook 9 shows `[data-qr-fallback]` on load error.
  - `outing_qr` (`/<uuid>/qr.svg`, `/<uuid>/qr.png`) encodes the same `share_url`. It returns **404 unless `can_view` and `is_participant`**, for anonymous visitors too (no login redirect, like `.ics`), and on `QrDataTooLong`. It sends `Cache-Control: private, no-store`, and the SVG also gets a strict CSP. The QR is generated on the server so a private link never goes to a third-party API or CDN. Don't add a QR package.
- **Anonymous visitors on `outing_detail`** who can't view the outing (private, *or no such outing*) are redirected to `login?next=<path>`. Signed-in users still get 404. Redirecting for unknown ids too means the redirect reveals nothing. Logging in grants nothing: `can_view` runs again, so a stranger lands on a 404 and a public outing shows only "Request to join". `outing_ics` and every other endpoint keep their 404 or login rules.
- **Returning after auth:** `next` wins, but only if `is_safe_local_url()` (`url_has_allowed_host_and_scheme`, same host, https when secure). Otherwise the session fallback `AUTH_RETURN_SESSION_KEY` applies. It is set by `remember_auth_return()` when an anonymous visitor opens an outing, re-validated, and popped once used. Otherwise the default applies (`LOGIN_REDIRECT_URL` `/`, or the outing list after registering).
  - `accounts/login/` is `views.CircleLoginView`, which is Django's `LoginView` plus the session fallback. It is routed before `django.contrib.auth.urls`.
  - `register` honours `next` the same way. Login and register pass `next` to each other's links, and the detail page's Log in and Create account buttons carry `next`.
- Never redirect to a user-supplied URL without `safe_next()` / `auth_next()` / `is_safe_local_url()`.

## Permission model (keep it centralised)

Always use these helpers. Don't hand-write `Q(owner=…) | Q(invited_members=…)` in views.

| Helper (`outings/models.py`) | Meaning |
|---|---|
| `Outing.objects.visible_to(user)` | public ∪ owned ∪ invited (anonymous users see only public) |
| `Outing.objects.participating(user)` | owned ∪ invited ∪ approved join request |
| `Outing.objects.plannable_by(user)` | participating ∩ visible_to: who may suggest, vote, rank, comment |
| `outing.can_view(user)` / `outing.can_plan(user)` / `outing.is_participant(user)` / `outing.is_owner(user)` | per-instance versions |
| `outing.participants()` | owner first, then members, deduplicated |
| `friends_of(user)` / `are_friends(a, b)` | accepted friendships, either direction |

Rules:
- A private outing the user can't view returns **404**, never 403. The one exception is that anonymous users on `outing_detail` are sent to log in (see **Share links**). Owner-only views use `get_object_or_404(Outing, public_id=…, owner=request.user)`. Planning views (activity create, vote, rank, comment) filter through `plannable_by()`, so an approved member of an outing that later turned private is locked out too. `join_outing` accepts only `visibility=PUBLIC`. `test_public_ids.py` holds the direct-URL matrix: add every new outing endpoint to `OUTING_ROUTES`.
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
- **Friend search** (`/friends/?q=`): `search_terms()` splits the query and drops a leading `@`. `member_search_filter(terms, prefix="")` requires every word to match `icontains` on username, profile `display_name`, `first_name` or `last_name`. **Never email**, which is private.
  - The query filters your friends list. `search_members(viewer, q)` lists other active members, excluding the viewer, with at least `MEMBER_SEARCH_MIN_LENGTH`=2 characters and at most 20 results, ranked exact username, then the same name in other capitals, then prefix, then alphabetical.
  - Each result's state (`none`/`sent`/`received`/`friends`) picks Add friend, Request sent or Accept request. The buttons post to `friend_request_send` with `next` set to the search URL.
  - On SQLite, `icontains` folds case for ASCII only, so "émile" won't match "ÉMILE". Postgres and MySQL fold Unicode.
- **Add by username:** Django usernames are case-sensitive, so `ADAPTER` and `adapter` can both exist. `FriendRequestForm` prefers the exact username, then a *unique* `iexact` match among active users. If it's ambiguous, it gives a validation error rather than `MultipleObjectsReturned` (a 500).
- **Friends:** a `Friendship` row is stored once per pair (`from_user` → `to_user`, PENDING or ACCEPTED). Sending a request back to someone who already asked you accepts theirs. Declining or cancelling deletes the row. DB constraints block duplicates and self-friendship. `InviteMemberForm(outing=…, inviter=…)` offers friends who aren't members yet as checkboxes. Its `cleaned_data["invitees"]` merges those with the username field.
- Use model constants (`Outing.PUBLIC`, `JoinRequest.APPROVED`, `Notification.INVITED`, …), not string literals, in Python.

## Notifications (`outings/notifications.py`)

- Create notifications only with `notify(recipients, kind, message, actor=…, outing=…, url=…)`. It skips the actor and duplicate recipients and uses `bulk_create`. Call it inside the same `transaction.atomic()` as the change it reports.
- Events: invites, join requests and decisions, new activities, comments, status changes, reminders, friend requests and acceptances. Email goes out only when `NOTIFICATION_EMAILS_ENABLED` is set **and** the recipient opted in on their `Profile` **and** has an email address. It is sent on commit, and failures are logged rather than raised.
- The navbar badge uses the lazy `unread_notification_count` from the context processor, so the query runs only when a template renders it.

## Start time, reminders and calendar

- `start_time` is optional; `starts_at` is aware in `TIME_ZONE` (midnight without a time); `reminder_minutes` comes from `Outing.REMINDER_CHOICES`. `send_outing_reminders` notifies participants once (`reminder_sent_at`) when `reminder_due()` is true. `OutingForm.save()` resets `reminder_sent_at` when the date, time, or reminder changes.
- `/<public_id>/calendar.ics` follows the detail page's `can_view` and 404 rules, also returns 404 when there's no date, and sends `Cache-Control: private, no-store`.
- `build_outing_ics()` writes RFC 5545 by hand (`UID:outing-<public_id>@host`, CRLF, 75-octet folding, TEXT escaping). No time → all-day (`DTSTART;VALUE=DATE`, exclusive `DTEND`); with a time → **floating** local time, 2 h (multi-day: to midnight after the last day). Adds `STATUS` and a reminder `VALARM`.

## Media and uploads

- Banners: `media/outing_banners/`. Gallery: `media/outing_images/<outing_id>/<uuid>.<ext>` plus `<uuid>_thumb.<ext>`. Limits: 5 MB, jpg/jpeg/png/gif/webp only, and at most `Outing.MAX_GALLERY_IMAGES = 5` photos. Validation lives in `forms.py`.
- After validation, `optimise_or_error()` → `images.optimise_upload()` applies EXIF orientation, **re-encodes without metadata** (removing GPS), and caps the longest side at 2048 px. Animated GIF and WebP files are kept as they are.
- `save_gallery_images()` calls `OutingImage.generate_thumbnail()` (480 px); templates use `photo.thumbnail_url` (falls back to the full image). `alt_text` holds the caption. `outing_gallery_update` saves `alt_text-<id>` and `position-<id>`, sorts the photos, and renumbers them from 0. The edit page adds native HTML drag-and-drop, which rewrites the number inputs, so it also works without JS.
- File deletion always goes through `delete_files_on_commit()` (`media_files()` includes thumbnails; empty gallery folders are removed). FilePond runs with `storeAsFile: true`, so files travel in the normal multipart POST. Initialisation is in `base.html`.

## Meeting location, maps and geocoding

- `Outing.location` is free text (max 500 characters): a place name, `lat, lng`, a Google, Apple, or OSM link, `maps.app.goo.gl`, `geo:`, or any http(s) link. `outing.map_location` returns a parsed `MapLocation` (kinds: place, coordinates, google_maps, short_link, link). Templates use only its properties (`label`, `embed_url`, `directions_url`, …), so never build map URLs in templates or views.
- Parsing does **no network I/O**. The only two network calls run **once at save time** inside `Outing.sync_location_data()`, never from views or templates: `resolve_short_link()` (https, allow-listed hosts, ≤3 manual redirects, never reads the body) and `geocoding.geocode()` (only when `GEOCODING_ENABLED`, `kind == "place"` without coordinates; one request, size-capped JSON, range-checked).
- Derived fields are `resolved_location_url`, `latitude`, `longitude`, and `coordinates_source` (`""`, `parsed`, or `geocoded`). `OutingForm.save()`, `OutingAdmin.save_model()`, and `sync_outing_locations` set them, syncing only when the location changed or a short link is still unresolved.
  - Statuses: `empty`, `parsed`, `resolved`, `unresolved`, `skipped`, `geocoded`, `not_found` (the last two failures show a message). `sync_outing_locations` never wipes geocoded coordinates, and with `--geocode` it sleeps 1 s between lookups (Nominatim's policy).
- `validate_location` allows only the `http`, `https`, and `geo` schemes. The map page `/map/` shows `visible_to().active().upcoming().with_coordinates()` with Leaflet and OSM tiles. Popups are built with `textContent`, and geocoded pins are labelled "approximate". The tile layer needs `referrerPolicy: "strict-origin-when-cross-origin"`.

## Search and filters

- `OutingFilterForm` reads GET parameters: `q`, `place`, `activity`, `date_from`, `date_to`, `status`, `visibility`, and `show`. Invalid values are dropped, never errors. Always bind it to `request.GET`, even when empty.
- `.filter(qs, user)` uses the queryset helpers `search()` (title, description, location, or activity name via `Exists`), `at_place()`, `with_activity()`, and `in_date_range()`. The date range is an overlap test on `Coalesce(end_date, proposed_date)`. Filtering applies on top of `visible_to()`, so search never reveals private outings.

## Forms

- `OutingForm` requires `proposed_date` at form level. The past-date check applies on create and when the date changes. `status` and `voting_mode` are optional in POST data and keep their current values when omitted.
- `ActivityForm(outing=…)`, `InviteMemberForm(outing=…, inviter=…)`, and `FriendRequestForm(user=…)` need those keyword arguments. `ProfileForm` also edits `user.email` (unique, see **Accounts**).

## Tests (`outings/tests/`)

- Base class: `helpers.MediaTestCase`. It gives each test its own temporary `MEDIA_ROOT` and creates the users `owner`, `friend`, and `stranger`, who get Profiles through the signal. Use `make_image()` and `future(days)`.
- **No internet:** `outings.maps._fetch_redirect` and `outings.geocoding._fetch_json` are patched to fail. To get a result, set `self.blocked_fetch.return_value` or `self.blocked_geocode.side_effect = None` plus `.return_value`. The real fetchers are tested only against a local `http.server`.
- Use `self.captureOnCommitCallbacks(execute=True)` when asserting file deletion or notification emails (`mail.outbox`).
- Files: `test_models`, `test_forms`, `test_views_access`, `test_flows`, `test_location`, `test_short_links`, `test_calendar`, `test_outing_map`, `test_settings_env`, `test_search_filters`, `test_geocoding`, `test_profiles_friends`, `test_status_reminders`, `test_images`, `test_engagement`, `test_share_links` (share card, `next`/session return, open redirects), `test_sharing` (QR golden hashes, QR access, email fallback), `test_friend_search`, `test_landing`, `test_password_reset`, `test_deployment` (mailer settings and `check --deploy` in subprocesses, Brevo, `send_test_email`, logging), `test_public_ids` (direct-URL matrix), `test_migrations_public_id`. Registration POSTs in tests must include `email`. Don't add an `outings/tests.py`.

## UI layer (see `docs/2026-12-05-ui-polish-ralph-loop.md`, iteration 4 = frontend-design audit)

- **Tokens:** `app.css` `:root` defines the palette and maps it onto Bootstrap's `--bs-*` variables. Put new styles in `app.css` using the tokens: no inline styles, no new colours, no Sass.
  - Palette: pine `#173b2f` (ink), fern `#2f6b4f` (`--olc-brand`, actions), lichen `#e6efe6`, fog `#f2f4f1` (page), berry `#b4384f` (danger and counts), and **marigold `#f2b33d`** (`--olc-accent`), used only for "what matters now". Use `--olc-accent-ink` for marigold text.
- **Type:** Bricolage Grotesque Variable (Fontsource `wdth.css` on jsDelivr, loaded in `base.html`). Body at normal width. Headings use `--olc-heading-stretch` (84%), and `.page-title`, the hero and the brand use `--olc-display-stretch` (76%) at weight 800.
- **Identity rules (anti-slop):**
  - No gradients as decoration, no purple, no all-caps labels, no `A · B` meta strings, no monospace, and no ✨ icons.
  - Numbers only for real sequences.
  - Depth comes from borders: `--olc-shadow*` are `none`, and only menus, toasts and sticky bars use `--olc-shadow-lg`.
  - Radius steps down with hierarchy (14, 10 and 8 px, with round pills).
  - No hover lifts.
  - Placeholder covers are `.cover-placeholder.cover-tone-{0..4}`: flat tones under the contour SVG.
  - The page background is **solid fog everywhere**. The only texture outside the pine panels is the signed-out hero's `.hero-texture` (see **Landing**).
- **Pages:** back links are `btn-ghost btn-sm` + `arrow-left`; messages are a toast stack in `base.html`; `scroll-padding-top` clears the sticky header.
- **Icons and avatars:**
  - `{% icon "pin" 16 "class" %}` renders an inline SVG from `ICONS` in `outings_extras.py` (including `share`, `qr` and `mail`). Icons are decorative (`aria-hidden`), so always pair them with text.
  - `{% avatar user "xs|sm|md|lg|xl" %}` renders initials, with the hue picked by user from `AVATAR_HUES` (palette hues only).
  - Never use emoji as icons.
- **Components:** `.surface`/`-body`/`-head` (cards), `.page-header`/`.page-title`/`.page-subtitle`, `.pill` (`-public`, `-private`, `-planned`, `-confirmed`, `-completed`, `-archived`, `-member`, `-pending`, `-leading`, `-muted`), `.side-title` + `.count-soft`, `.row-list` + `.row-actions`, `.empty-state`/`.empty-icon`, `.form-section` + sticky `.form-actions`, `.choice-card`/`.check-card`, `.facts`, and `.auth-shell`/`.auth-card` for every account page.
- **Buttons:** one `btn-primary` per area, `btn-light` for secondary actions, and `btn-ghost` for tertiary ones. Destructive actions go in an overflow menu, a footer, or a modal, never next to the main action.
- **`app.js` hooks (no-JS fallback is mandatory):** `data-busy-text`, `data-confirm`, `data-copy-target` (+ `data-copied-text`, `[data-copy-status]`; button `hidden`), `data-native-share` (+ `[data-share-fallback]`; button `hidden`), `data-qr-image`/`-fallback`/`-downloads`/`-hint`, `data-autosubmit`, `data-autodismiss`, gallery thumb sync. Hooks 7 and 8 share `copyText()`/`announce()`. Password Show/Hide is `_password_toggle.html` (`data-toggle-password`).
- **View context added for the UI:** `top_score` (vote meter), `pinned_only` on map points (show "Pinned location", not raw coordinates), `has_friends` (invite copy), and on the list `is_filtered` / `show_landing_hero` (see **Landing**).
- **Landing (`outing_list`, see `docs/2026-12-09-landing-hero-and-signed-in-list.md`):**
  - `is_filtered` is true for a search, Public/Private, or any advanced filter. "Mine" is a view, not a filter. It drives "match your filters" and the no-match empty state.
  - `show_landing_hero` = signed out, not filtered, and on the "All" view. **Members never see the hero:** they get the `<h1>` header (`data-testid="list-header"`) and then the filter bar.
  - **One `<h1>` per page.** Beside the hero, the directory heading is `<h2 class="page-title">Public outings</h2>`. Under the hero the empty state is text only, because the hero already has Create an account.
  - **Hero:** `.hero.hero-band` is a lichen band (1px border, 14 px radius) around the pine `.hero-panel` (10 px). `.hero-texture` (`aria-hidden`) is a fern fill masked by `contours-hero.svg` and feathered by a radial-gradient *mask* (gradients only as masks, never visible fills); it's `display: none` outside `@supports (mask-image)` and under `forced-colors`. The lead uses `--olc-text` (muted dips to 4.38:1 over the contours). `.hero-actions` buttons go full width below 576 px.
- **Tests:** the tests rely on visible strings and `data-testid` attributes (`photo-caption`, `archived-notice`, `ics-link`, `start-time`, `card-location`, the `Meeting place:` hidden label, `Rank choices`, `Organizer tools`, and so on). Grep `outings/tests` before renaming any copy.
- **Visual verification:** run a demo server against a scratch `DATABASES`/`MEDIA_ROOT`, take Playwright screenshots at 1280 and 390 px, and check `scrollWidth - clientWidth == 0`. Turn off the browser cache, because `app.css` is not hashed in dev.

## Conventions

- Function-based views, Bootstrap 5 markup, and Django messages for feedback (`MESSAGE_TAGS` maps error to `danger`). Templates extend `outings/base.html` and use `{% load outings_extras %}` for `|display_name`.
- After model changes, run `makemigrations`. Write migrations by hand when Django would prompt (see 0011), and use a data migration for backfills (see 0015, which creates profiles, and 0016–0019 for adding a unique field to existing rows). Back up `db.sqlite3` before migrating.

## Next Steps

- **Deploy follow-ups:** switch to `CompressedManifestStaticFilesStorage` for cache-busting, which needs a test-time storage override. Self-host the Bootstrap, FilePond and Leaflet CDN files. Give banner uploads random names (`/media/` is public by URL).
- **Dark mode:** add a `[data-bs-theme=dark]` block (pine surfaces, lichen text, marigold unchanged). **Font:** vendor the Bricolage `wdth` woff2 files into `static/` (offline, no third-party requests).
- **Inline voting:** `fetch` + server-rendered partial swaps for votes and comments, keeping the POST fallback. **Ordering:** past outings after upcoming on "All", plus pagination.
- **Mobile filter bar:** fold the wrapping Search button into the field at 390 px. **A11y/browser tests:** axe/Lighthouse every page; turn the Playwright checks into a smoke suite. **Accounts:** email verification, login by email, rate-limited reset requests. **Roadmap:** `PLAN.md` → *Future Roadmap*.
