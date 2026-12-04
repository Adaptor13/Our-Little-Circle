# CLAUDE.md — Our Little Circle

A Django 6.1 social-planning app: outings, privacy and membership, activity suggestions, one-vote-per-outing voting, banner and gallery uploads, a meeting location with a Google Maps preview and directions, `.ics` calendar export, and an upcoming-outings map.

## Commands (PowerShell, run from this folder)

```powershell
..\Scripts\python.exe manage.py runserver        # dev server at http://127.0.0.1:8000/
..\Scripts\python.exe manage.py test             # full suite (197 tests, no internet needed)
..\Scripts\python.exe manage.py check
..\Scripts\python.exe manage.py makemigrations --check --dry-run
..\Scripts\python.exe manage.py sync_outing_locations [--resolve-short-links]   # recompute coordinates
```

- The venv is the **parent** directory (`myworld/`): `..\Scripts\python.exe`, or activate it with `..\Scripts\Activate.ps1`.
- Dependencies are pinned in `requirements.txt` (Django 6.1.2, Pillow 13.0.0). There are deliberately no other runtime dependencies.

## Config, secrets and git

- `settings.py` reads everything sensitive from the environment via `my_little_circle/env.py`, a dependency-free `.env` loader in which real environment variables win.
- Variables: `DJANGO_DEBUG` (default **False**), `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `GOOGLE_MAPS_EMBED_API_KEY`, `SHORT_LINK_RESOLUTION_ENABLED`, and `SHORT_LINK_TIMEOUT_SECONDS`. `.env.example` documents them all.
- `get_secret_key()` returns a dev-only key when DEBUG is on and no key is set. When DEBUG is off it **refuses** a missing key, a key shorter than 50 characters, or a `django-insecure-…` key.
- Never hardcode secrets, never commit `.env`, and never print the key. Add new settings to `.env.example` with an empty placeholder.
- The git root is `myworld/`, which is also the venv. The root `.gitignore` starts with `/*` and then lists back in only `my_little_circle/`, `README.md`, and `.gitignore`. `my_little_circle/.gitignore` ignores `.env`, the DB, `media/`, caches, and IDE files. Check with `git add --dry-run --all` (`test_settings_env.py` does the same). Don't commit unless asked.
- **Encoding:** source files are UTF-8 without a BOM. Don't rewrite them with Windows PowerShell 5.1 `Get-Content`/`Set-Content`, which reads them as ANSI and garbles `“ ” ’`. Use the Edit tool or Python.

## Layout

- `my_little_circle/` holds settings and the root URLconf (`accounts/` auth URLs, `accounts/register/`, media served when DEBUG is on).
- `outings/` is the only app. Its models, forms, views, urls, admin, templates, and tests are in the standard places.
- `templates/registration/` holds the login and register pages and extends `outings/base.html`.
- `docs/YYYY-MM-DD-*.md` are dated decision logs. Add a new one for significant changes.

## Permission model (keep it centralised)

Always use these helpers. Don't hand-write `Q(owner=…) | Q(invited_members=…)` in views.

| Helper (`outings/models.py`) | Meaning |
|---|---|
| `Outing.objects.visible_to(user)` | public ∪ owned ∪ invited (anonymous users see only public) |
| `Outing.objects.participating(user)` | owned ∪ invited ∪ approved join request |
| `outing.can_view(user)` / `outing.is_participant(user)` / `outing.is_owner(user)` | per-instance versions |
| `outing.participants()` | owner first, then members, deduplicated |

Rules:
- A private outing the user can't view returns **404**, never 403.
- Owner-only views look objects up with `get_object_or_404(Outing, pk=…, owner=request.user)`, so non-owners get 404.
- Participant-only views filter through `Outing.objects.participating(request.user)`.
- Every mutation view uses `@login_required` and `@require_POST` (except form views that need GET).
- Redirects after POST may honour `next`, but only through `safe_next()` in `views.py`, which guards against open redirects.

## Domain rules

- **Votes:** each user gets one vote per outing. This is enforced in `vote_activity` inside `transaction.atomic()`. Voting for the same activity again withdraws the vote. The DB constraint covers only (activity, user).
- **Join requests:** one per user per outing (DB constraint). Statuses are `JoinRequest.PENDING/APPROVED/REJECTED`. Rejected users can't re-request. Inviting someone auto-approves their pending request. Removing a member deletes their approved request and their votes on that outing.
- Use the model constants (`Outing.PUBLIC`, `JoinRequest.APPROVED`, …), not string literals, in Python code.

## Media and uploads

- Banners go to `media/outing_banners/`. Gallery photos go to `media/outing_images/<outing_id>/<uuid>.<ext>` (see `outing_image_upload_to`).
- Limits: 5 MB per image, jpg/jpeg/png/gif/webp only, at most `Outing.MAX_GALLERY_IMAGES = 5` gallery photos counting existing ones. Validation lives in `forms.py` (`MultipleImageField`, `validate_image_size`, `validate_image_extension`). Pillow verification comes from `forms.ImageField`.
- File deletion always goes through `delete_files_on_commit()` in `views.py`, which deletes after the transaction commits and removes empty gallery folders. Don't delete files before the DB change has committed.
- FilePond runs with `storeAsFile: true`, so files travel in the normal multipart POST and there is no separate upload endpoint. Initialisation is in `outings/base.html`. Each `<input class="filepond">` gets `allowMultiple` from its `multiple` attribute and `maxFiles` from `data-max-files`. Browsers can't refill file inputs after a failed POST, so the form tells users to choose their files again.

## Meeting location and maps (`outings/maps.py`)

- `Outing.location` is one free-text `CharField` (max 500, blank OK, migration 0012). It accepts a place name or address, `lat, lng`, a Google Maps link (full or `maps.app.goo.gl`), an Apple Maps or OpenStreetMap link, a `geo:` URI, or any http(s) link.
- `outing.map_location` (a plain property, not cached) calls `parse_location()` and returns a `MapLocation` or `None`. Its `kind` is one of `place`, `coordinates`, `google_maps`, `short_link`, or `link`. It exposes `label`, `query`, `embed_url`, `open_url`, `directions_url`, `apple_maps_url`, and `external_link`. Templates only use these properties, so don't build map URLs in templates or views.
- Query priority for Google links: the exact pin `!3d…!4d…`, then the `/place/<name>`, `/search/<q>`, or `/dir/…/<dest>` path, then the `q`, `query`, `destination`, `daddr`, `ll`, or `center` parameters, then the `@lat,lng` viewport.
- Embed: when the `GOOGLE_MAPS_EMBED_API_KEY` env var or setting is set, the official Embed API is used; otherwise the key-less `https://www.google.com/maps?q=…&output=embed`. Directions use `https://www.google.com/maps/dir/?api=1&destination=…` with no origin, so phones start from the current GPS position.
- Parsing does **no network I/O**. The only network call in the app is `resolve_short_link()`, which runs **once at save time**. It requests https only, and only from the allow-listed `maps.app.goo.gl` and `goo.gl/maps` hosts; every hop is re-checked. Redirects are followed manually, up to 3. It returns as soon as it gets a Google Maps URL, without fetching that URL. It never reads response bodies. Each request is limited to `SHORT_LINK_TIMEOUT_SECONDS`, with a total budget of twice that. On failure it logs and returns `""`. Don't call it from views or templates.
- Derived fields (migration 0013) are `resolved_location_url`, `latitude`, and `longitude`. They're set only by `Outing.sync_location_data()`, which `OutingForm.save()`, `OutingAdmin.save_model()`, and `sync_outing_locations` call. Sync happens when the location changed or a short link is still unresolved; see `needs_location_sync`. The status `"unresolved"` causes a warning message. `parse_location(text, resolved_url=…)` makes a resolved short link behave like its full Google URL. `MapLocation.coordinates` comes from a numeric query, otherwise from the link's `@viewport`, `ll`, or Apple `ll`. Place names aren't geocoded.
- `Outing.objects.upcoming()` matches outings whose end date (or proposed date, when there's no end date) is today or later. `.with_coordinates()` keeps only those with latitude and longitude.
- Validation: `validate_location` runs as a model validator, which also covers the admin. Only `http`, `https`, and `geo` schemes are allowed. `OutingForm.clean_location` calls `normalize_location`, which collapses whitespace and adds `https://` to `www.` and `maps.` links. The parser also treats any unsafe scheme as plain text, so it is never output as an `href` or `src`.
- UI: `templates/outings/_meeting_place.html` is included on the detail page. The list card and the preview popup show `loc.label`. External links use `target="_blank" rel="noopener noreferrer"`.
- **"Use my current location"** is inline JS in `outing_form.html`. It writes `lat, lng` (6 decimals) into the location field and offers Undo. The button stays hidden without `navigator.geolocation` or a secure context (https or localhost).
- **Map page** `/map/` (`outing_map`) shows `visible_to(user).upcoming().with_coordinates()` using Leaflet 1.9.4 with OpenStreetMap tiles. Data is passed with `json_script`, and popups are built with `textContent`, never HTML strings. The tile layer needs `referrerPolicy: "strict-origin-when-cross-origin"`; without it OSM returns 403 because the site's Referrer-Policy is same-origin.

## Calendar export (`outings/calendar.py`)

- `/<id>/calendar.ics` (`outing_ics`) uses the same `can_view` and 404 rules as the detail page, and also returns 404 when the outing has no date. It sends `Cache-Control: private, no-store`.
- `build_outing_ics()` writes RFC 5545 by hand: CRLF line endings, folding at 75 octets (UTF-8 safe), and TEXT escaping. Each outing is an **all-day** event: `DTSTART;VALUE=DATE` with an *exclusive* `DTEND` (last day + 1). It includes `LOCATION`, `GEO`, `URL`, and a description containing directions. `UID` is `outing-<pk>@<host>`.

## Forms

- `OutingForm` makes `proposed_date` required at form level (the DB column stays nullable). The past-date check applies on create and whenever the date changes, so old outings can still be edited. The `min` attribute is set in `__init__`, not at import time.
- `ActivityForm(outing=…)` and `InviteMemberForm(outing=…)` require the `outing` keyword argument.

## Tests (`outings/tests/`)

- Base class: `helpers.MediaTestCase`. It gives each test its own temporary `MEDIA_ROOT` (via `_pre_setup`) and creates the users `owner`, `friend`, and `stranger`. Use `make_image()` for real in-memory images and `future(days)` for valid dates.
- Use `self.captureOnCommitCallbacks(execute=True)` when asserting that files were deleted.
- Files: `test_models.py` (querysets, helpers, constraints), `test_forms.py` (date and image validation), `test_views_access.py` (404/302/405 matrix), `test_flows.py` (media, membership, voting, and registration end to end), `test_location.py` (parser, URL building, validation, and detail and list rendering). `outings/tests/` is a package, so don't add an `outings/tests.py` because the two would clash.
- `test_short_links.py`, `test_calendar.py`, `test_outing_map.py`, and `test_settings_env.py` cover the resolver, the `.ics` output, the map and coordinates, and env config plus git hygiene.
- **No internet in tests:** `MediaTestCase` patches `outings.maps._fetch_redirect` to fail. Tests that need a successful lookup set `self.blocked_fetch.return_value`. The real fetcher is only tested against a throwaway local `http.server` on 127.0.0.1. Pure parser tests use `SimpleTestCase`.

## Conventions

- Function-based views, Bootstrap 5 markup, and Django messages for user feedback (`MESSAGE_TAGS` maps error to `danger`).
- Templates extend `outings/base.html`. Use `{% block extra_head %}` and `{% block extra_scripts %}` for per-page CSS and JS.
- After model changes, run `makemigrations` and commit the migration. Write the migration by hand if Django would otherwise prompt for a default on existing rows (see 0011).
