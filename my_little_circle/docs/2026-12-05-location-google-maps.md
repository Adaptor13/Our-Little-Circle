# 2026-12-05 — Meeting location and Google Maps

Decision log for adding a meeting place to outings, with an embedded Google Maps preview and GPS directions. This follows [2026-12-05-completion-build.md](2026-12-05-completion-build.md).

## Goal

Organizers enter where people should meet in whatever form they have: a typed address, a place name, a link copied from Google Maps (desktop URL or phone share link), coordinates, or another map link. Everyone who can see the outing gets a map preview, an "Open in Google Maps" button, and a one-tap "Get directions" button that starts from their current GPS position.

## What was built

| Area | Change |
|---|---|
| Schema | `Outing.location = CharField("meeting location", max_length=500, blank=True, default="", validators=[validate_location])`. **Migration 0012** (`0012_outing_location`) adds one column, and existing rows get `''`. The DB was backed up before migrating. |
| Parsing | New module `outings/maps.py`: `parse_location()` returns a `MapLocation` (`kind`, `label`, `query`, `link`) with the properties `embed_url`, `open_url`, `directions_url`, `apple_maps_url`, and `external_link`. |
| Validation | `validate_location` (a model validator, so the admin is covered too) and `normalize_location` (called from `OutingForm.clean_location`). |
| Model API | `Outing.map_location`, a property. |
| Form | `location` was added to `OutingForm` after the dates, with a placeholder and help text. |
| Admin | `location` was added to `list_display` and `search_fields`. Validation comes from the model validator. |
| UI | New partial `_meeting_place.html` on the detail page: label, a 16:9 lazy-loaded iframe, and Get directions, Open in Google Maps, Apple Maps, and Open location link buttons. The outing card and the preview popup on the list show the location and a Directions link. |
| Settings | `GOOGLE_MAPS_EMBED_API_KEY` is read from the environment and defaults to `""`. |
| Tests | `outings/tests/test_location.py` adds 45 tests. The suite now has **124** tests, and all pass. |
| Views | No changes. Templates read `outing.map_location`, and the existing `can_view` and 404 rules already hide private locations. |

## Decisions and why

1. **One free-text field instead of separate address, URL, lat, and lng columns.** People paste whatever their phone gives them, and a single box is the simplest thing to fill in. Everything about how to display or route to the location can be derived from that text, so a parser that runs at display time handles it. There's no geocoding, so separate lat/lng columns would have needed an external API. One field also means one validator and a one-column migration that can't break existing rows.
2. **Parse when displaying rather than storing parsed results.** Parsing is cheap string work with no I/O. Storing only the original text means parser improvements apply to old outings automatically, with no data migration. `map_location` is a plain property rather than a `cached_property`, so it can't go stale after an edit in the same request.
3. **No network calls.** Short share links (`maps.app.goo.gl`) could be resolved by following the redirect. That would add latency, a failure mode, and a server-side request to user-supplied URLs (an SSRF risk). Short links therefore keep working buttons (the Maps app handles directions once it opens the place) but get no preview. The page suggests pasting the full link or address.
4. **Google link parsing prefers the most precise signal.** For a Google link, the parser uses the first of these it finds:
   1. The `!3d…!4d…` coordinates, which are the exact pin.
   2. A place name from the `/place/`, `/search/`, or `/dir/` path.
   3. The `q`, `query`, `destination`, `daddr`, `ll`, or `center` query parameters.
   4. The `@lat,lng` viewport centre, which is only where the map was scrolled, so it comes last.
   The label is still the readable place name ("Eiffel Tower"), not the coordinates.
5. **Key-less embed by default, official Embed API when a key is set.** `https://www.google.com/maps?q=…&output=embed` works without a Google Cloud project, which suits a local or hobby app. It is an older, undocumented endpoint, so `GOOGLE_MAPS_EMBED_API_KEY` switches to the supported `maps/embed/v1/place` API without any code changes. The iframe sets `referrerpolicy="no-referrer-when-downgrade"` so key referrer restrictions work even though Django's default page policy is `same-origin`.
6. **Directions use the Google Maps URLs API (`/maps/dir/?api=1&destination=…`) with no origin.** This is Google's documented cross-platform format. On Android and iOS it opens the Google Maps app if installed (otherwise the website), and with no origin it starts from the device's current location. That gives "one-tap GPS navigation" without the site ever asking for the user's location. An Apple Maps link (`maps.apple.com/?daddr=…`) is offered too for iPhone users without Google Maps.
7. **"Open in Google Maps" keeps the user's own Google link.** A pasted link can carry more context than our parse (for example, the business listing). For text and other map links, it opens a Google search for the query.
8. **Strict schemes and safe-by-construction output.**
   - Only `http`, `https`, and `geo` are accepted, which blocks `javascript:`, `data:`, and `ftp:`.
   - The parser also never treats any other scheme as a link: a bad value stored through the shell is shown as plain text and turned into a Google search, never output in an `href` or `src`.
   - All output relies on Django auto-escaping. URL parts are encoded with `urlencode`, so `&` and `#` in place names can't break or inject parameters.
   - External links use `rel="noopener noreferrer"`, and non-Google sites also get `nofollow`.
9. **Validation is forgiving where it can be.** `www.…` and `maps.app.goo.gl/…` without a scheme get `https://` added. Repeated whitespace is collapsed. Text like "Room 5: Library" is allowed: a colon followed by a space isn't treated as a URL scheme.
10. **Privacy follows the existing outing rules.** A private outing's location shows only where the outing itself is visible: the detail page (404 for others) and the list (`visible_to`). No new permission code was needed.
11. **Tests are in `outings/tests/test_location.py`, not `outings/tests.py`.** The previous build turned `tests` into a package, and a `tests.py` next to a `tests/` package can't both be imported. Pure parser and URL tests use `SimpleTestCase`, so they don't need a database. Tests never contact Google.

## Fix made along the way

Browser testing showed the flash message `â€œE2E Map Picnicâ€ has been created.` A debugging edit in the previous session had re-saved `views.py` through Windows PowerShell 5.1 `Get-Content`/`Set-Content`. That read the UTF-8 file as ANSI, double-encoded the three curly-quoted messages, and added a BOM. A small script reversed the cp1252/UTF-8 double encoding and removed the BOM, changing exactly 3 lines. A regression test (`test_success_message_text_is_not_mojibake`) now checks the message, a scan found no other files with a BOM, and CLAUDE.md now warns against using PowerShell to rewrite source files.

## Verification

- `makemigrations` generated `0012_outing_location`, and `migrate` applied it. Afterwards, `makemigrations --check` reported no changes and `manage.py check` found no issues.
- `python manage.py test`: **124 tests OK**.
- Playwright against `runserver`:
  - A `javascript:` location was rejected with the inline error.
  - A scheme-less Google place link was saved with `https://` added. It rendered as "Eiffel Tower", and the Google iframe loaded (`maps/embed?…`) with the pin at the Eiffel Tower.
  - The directions link was `…/maps/dir/?api=1&destination=48.85837%2C2.294481`.
  - After editing the location to "Central Park Boathouse, New York", the map and buttons updated, including in a 390 px mobile viewport.
  - A short link showed buttons and the "preview isn't available" note, with no iframe.
  - The list card showed the location.
  - The smoke-test user and outing were deleted afterwards.

## Possible follow-ups

- Resolve short links once at save time, using an allow-listed host, a timeout, and a stored result, so they also get a preview.
- Add a "Use my current location" button (browser Geolocation API) to fill in coordinates when creating an outing on site.
- Add a calendar export (ICS) with the location filled in.
- Add a map of all upcoming outings, which would need stored coordinates or geocoding.
