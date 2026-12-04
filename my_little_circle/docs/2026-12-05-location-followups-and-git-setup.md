# 2026-12-05 — Location follow-ups and Git/environment setup

Decision log for the four follow-ups listed in [2026-12-05-location-google-maps.md](2026-12-05-location-google-maps.md), plus making the repository safe to push to GitHub.

## Summary

| Area | What changed |
|---|---|
| Config | `settings.py` reads `DJANGO_DEBUG`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, the Maps key, and the resolver settings from the environment or `.env`, using the new `my_little_circle/env.py`. The hardcoded key and `DEBUG = True` are gone. |
| Git | Root `myworld/.gitignore` rewritten as a whitelist. New `my_little_circle/.gitignore`. New `.env.example` with placeholders. Local `.env` created with a newly generated key. Root `README.md` points to the project. |
| Schema | **Migration 0013** adds `Outing.resolved_location_url` (URL, 2048), `latitude`, and `longitude` (`Decimal(9,6)`, nullable). It also backfills coordinates offline (no network) from existing locations. |
| Short links | `maps.resolve_short_link()` follows `maps.app.goo.gl` and `goo.gl/maps` links once, at save time. `Outing.sync_location_data()` stores the result. |
| Geolocation | A "Use my current location" button on the create and edit form (`navigator.geolocation`). |
| Calendar | `outings/calendar.py` and the `/<id>/calendar.ics` route. The detail page has an "Add to calendar (.ics)" button. |
| Map | `/map/` (`outing_map`) shows upcoming visible outings that have coordinates, using Leaflet and OpenStreetMap. A "Map" link was added to the nav bar. |
| Ops | `python manage.py sync_outing_locations [--resolve-short-links]`. The admin shows the derived fields as read-only and syncs them on save. |
| Tests | 73 new tests (124 → **197**) in `test_short_links.py`, `test_calendar.py`, `test_outing_map.py`, and `test_settings_env.py`. All pass with no internet access. |

## Decisions and why

### Environment and secrets
1. **A small built-in `.env` loader instead of `python-dotenv` or `django-environ`.** It needs about 60 lines and gives exactly the behaviour we want: real environment variables win, and a missing file is fine. Keeping `requirements.txt` to Django and Pillow means a fresh clone installs nothing extra. The parser handles comments, `export`, and quoted values, and it has its own tests.
2. **`DEBUG` defaults to False.** If `.env` is lost or the app is deployed without config, you never get a debug server with tracebacks. `.env.example` sets `DJANGO_DEBUG=True`, so copying it gives a working local setup in one step.
3. **The secret key is required in production and optional in development.** With DEBUG on and no key, a clearly labelled dev-only key from source is used. It isn't a secret, and it's refused when DEBUG is off. With DEBUG off, startup fails if the key is missing, shorter than 50 characters, or starts with `django-insecure-`. A subprocess test confirms the real settings module behaves this way.
4. **The old hardcoded key was retired, not moved.** It sat in a file that was never committed (the repo had no commits), but it was still a known value. The local `.env` was given a fresh 64-character random key. Existing sessions are invalidated, which is harmless locally.
5. **Production hardening is on only when DEBUG is off:** secure cookies (`DJANGO_SECURE_COOKIES`, default on), `SECURE_CONTENT_TYPE_NOSNIFF`, and an optional SSL redirect. Each can be switched off for local testing over plain http.

### Git layout
6. **A whitelist `.gitignore` at the repository root.** The git root `myworld/` is also the virtual environment (`Include/`, `Lib/`, `Scripts/`, `pyvenv.cfg`). Listing every venv path to ignore would be fragile, so the root `.gitignore` starts with `/*` and then lists back in only `my_little_circle/`, `README.md`, and `.gitignore`. Anything new at the root is ignored by default. Note: re-running `python -m venv` on that folder may restore venv's own one-line `.gitignore` (`*`); if that happens, restore this file.
7. **The project has its own `.gitignore` as well,** covering `.env`/`.env.*` (except `.env.example`), `venv/`, `.venv/`, `db.sqlite3`, `media/`, `__pycache__/`, IDE folders, and `.playwright-mcp/`. That keeps it safe if the project is later moved into a standalone repository with `.venv` inside it, which is the layout the README recommends for new clones.
8. **Checked through git itself, not just by reading the patterns.** `git add --dry-run --all` lists 65 project files (including this log) and nothing else. `git check-ignore -v` confirms `.env`, `db.sqlite3`, `media/`, `__pycache__/`, `Lib/`, `Scripts/`, and `pyvenv.cfg` are all ignored. A scan of the files that would be added found no keys or private keys. A test (`test_git_would_not_track_secrets_or_runtime_files`) repeats the dry run on every test run. **Nothing was staged or committed.** The repository does contain 3 commits under `refs/agents/<session>/checkpoints/…`. These are checkpoints created automatically by the agent host tool, not by this work. They are on no branch and each has an **empty tree** (0 files). A normal `git push` sends branches only, so they won't be published. Avoid `git push --mirror`, which would also push those refs and their author metadata.

### Short-link resolution
9. **Resolution happens at save time and is stored, never done per page view.** A network call during page rendering would slow pages down and could leak viewers' timing to Google. Results are saved in `resolved_location_url`, and `parse_location(text, resolved_url=…)` then treats the short link like its full URL. The user's original text stays in `location`.
10. **Safety rules (to prevent SSRF):**
    - Only `https` URLs on `maps.app.goo.gl` or `goo.gl/maps` are ever requested, with no custom ports or credentials.
    - Redirects are **not** followed automatically. Each `Location` is checked again, at most 3 hops.
    - As soon as a hop points at a Google Maps URL, that URL is returned without being fetched. A Google consent-page wrapper is unwrapped from its `continue` parameter without fetching it.
    - Response bodies are never read. Results longer than 2048 characters are rejected.
    - `SHORT_LINK_TIMEOUT_SECONDS` (default 3) applies to each request, and the whole lookup has a budget of twice that.
    - Every failure is logged and returns `""`. Saving never fails because of the network.
    - The user agent is a generic `OurLittleCircle-LinkResolver/1.0`, with no user or site details.
11. **Retries when an unresolved link is saved again.** `needs_location_sync()` re-syncs when the location text changed, or when it's still an unresolved short link, so saving again (or `sync_outing_locations --resolve-short-links`) retries. A resolved link that hasn't changed is never fetched again. If resolution fails, the user sees a warning but the outing still saves.
12. **The migration doesn't make network calls.** Migration 0013 only parses existing text. Resolving short links for older rows is an explicit step: `sync_outing_locations --resolve-short-links`.

### Coordinates and map
13. **Store coordinates only when they can be read from what was entered; no geocoding.** Coordinates come from typed `lat, lng`, `geo:` links, the exact Google pin (`!3d!4d`), a Google `@viewport` or `ll`/`center` (approximate), an Apple Maps `ll`, or an OpenStreetMap `mlat`/`mlon` or `#map=`. Geocoding plain place names would need a paid key (Google) or a third-party service with strict usage rules (Nominatim). It would also send users' location text to another service. The geolocation button covers the common case of creating an outing while at the place. Geocoding is listed as a follow-up.
14. **`DecimalField(9, 6)`** gives about 10 cm precision and stores exact values, without float rounding in the database or in `.ics` `GEO` lines.
15. **The overview map uses Leaflet with OpenStreetMap, not Google.** Google's key-less embed shows only one place. Showing many pins needs the Maps JavaScript API with a billing-enabled key. Leaflet 1.9.4 (pinned on the jsDelivr CDN) with OSM tiles needs no key and has proper attribution. Directions links on the map still open Google Maps.
16. **OSM tiles require a referrer.** The first browser test showed every tile as "403 Access blocked". OSM's tile usage policy requires a `Referer` header, and Django's default `Referrer-Policy: same-origin` sends none to other sites. Rather than relaxing the policy for the whole site, the tile layer sets `referrerPolicy: "strict-origin-when-cross-origin"`, which sends only the origin, never page paths. All 30 tiles then returned 200. A regression test checks the setting.
17. **Map data is XSS-safe.** Points go through `json_script`, which escapes `<`. Popups are built with DOM nodes and `textContent`, never HTML strings, because outing titles come from users. A list under the map gives the same information without JavaScript and keeps it accessible.
18. **"Upcoming" means the outing's last day (end date, or proposed date when there's no end date) is today or later,** so multi-day outings stay on the map until they finish. The map uses `visible_to(user)`, so private outings appear only for the organizer and invited members. A counter shows how many upcoming outings have no coordinates.

### Geolocation button
19. **It's shown only when it can work.** It's hidden without `navigator.geolocation` or a secure context, since browsers allow geolocation only over https or on `localhost`. A short tip explains this.
20. **Location is requested only when the user clicks the button,** never on page load. It uses `enableHighAccuracy` and a 15-second timeout. Denied, unavailable, and timeout errors each get a clear message and leave the field unchanged. Success writes `lat, lng` to 6 decimals and shows the reported accuracy, plus an **Undo** link when it replaced existing text. The value then goes through the normal parser, so it's validated and stored as coordinates.

### Calendar export
21. **All-day events.** Outings have dates but no times, so events use `DTSTART;VALUE=DATE` and an exclusive `DTEND` (last day + 1, as RFC 5545 requires). DATE values have no time zone, so the event appears on the right days in every calendar. An optional start time is a follow-up.
22. **Written by hand, with no library.** RFC 5545 needs only TEXT escaping (`\ ; , newline`), CRLF line endings, and folding at 75 octets without splitting multi-byte UTF-8 characters, all covered by tests. The event includes `UID` (`outing-<pk>@<host>`, stable across downloads, so re-importing updates rather than duplicates), `DTSTAMP`, `SUMMARY`, `DESCRIPTION` (organizer, place, directions link, outing link), `LOCATION` (the readable label), `GEO`, `URL`, `CLASS`, and `TRANSP:TRANSPARENT` (all-day plans don't block time).
23. **Same access rules as the detail page.** Private outings return 404 for anyone who can't view them. Responses send `Cache-Control: private, no-store` so shared caches never keep private plans.

## Verification

- `makemigrations` generated 0013, the backfill step was added, and `migrate` applied it. The database was backed up first. `makemigrations --check` reports no changes, and `check` reports no issues.
- `python manage.py test`: **197 tests OK**. They cover:
  - the resolver: allow-list, local-server proof that redirects aren't followed, timeout behaviour, the total time budget, refusing internal addresses, consent unwrapping, and the redirect cap;
  - storing results at save time, retrying, skipping unchanged links, the setting that disables lookups, and the management command;
  - extracting coordinates for every input type, plus `upcoming()` and the map view's visibility and payload;
  - `.ics` structure, folding, escaping, and permissions;
  - the env parser, secret-key rules, a subprocess load of the real settings, and git hygiene.
- **Live resolver check:** a made-up `maps.app.goo.gl` code returned Google's 404, which was handled gracefully in about 1.5 seconds. A real share link wasn't available, so a successful live resolution wasn't run. That path is covered by mocks and by the local-server tests.
- **Playwright against `runserver`:**
  - The geolocation button filled a mocked position (Trafalgar Square), which saved as coordinates with a map preview.
  - Denied, unavailable, and timeout errors were tested with a stubbed geolocation API: each showed its message, left the field unchanged, and re-enabled the button. Undo restored the previous text.
  - The `.ics` downloaded as `e2e-trafalgar-meetup.ics` with `text/calendar` and correct dates, escaping, and `GEO`.
  - `/map/` showed both pins with working popups, and an anonymous visitor saw only the public outing.
  - Smoke-test data was deleted afterwards.
- **Privacy note from testing:** clearing geolocation permissions in the automation browser didn't deny access. Chrome returned the host machine's real approximate position. It was never submitted (Undo restored the field), wasn't recorded anywhere, and all screenshots were deleted. Error paths were then tested with a stubbed `navigator.geolocation` instead.

## Possible follow-ups

- Optional geocoding of plain place names (behind a setting, cached, respecting the provider's terms).
- An optional start time and duration, so `.ics` events can be timed (stored as floating local time).
- Self-hosting Leaflet and choosing a tile provider with an SLA for production; OSM's volunteer tiles suit light use only.
- Rate-limiting short-link lookups per user if the app is ever opened to the public.
