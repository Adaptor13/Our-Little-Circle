# 2026-12-05 — Search, scheduling, social, media, and notifications

Decision log for the six features taken from the README's "What's next" list. All of them shipped in one change with migrations **0014** (schema) and **0015** (profile backfill).

## Scope

| Feature | What shipped |
|---|---|
| Search and filters | `OutingFilterForm` with text, place, activity, date range, status, visibility, and current/archived filters. Optional `start_time`, `reminder_minutes`, the `send_outing_reminders` command, and timed `.ics` events with `VALARM` |
| Geocoding | Optional `outings/geocoding.py` (Nominatim by default). Geocoded pins are marked "approximate" on the map. `sync_outing_locations --geocode` backfills existing outings |
| Profiles and friends | `Profile` (display name, area, bio, email opt-in), `Friendship` (request, accept, decline, cancel, unfriend), profile, friends, and edit pages, and friend checkboxes in the invite form |
| Status and archive | `status` (planned, confirmed, completed), `archived_at`, quick status and archive controls, and the `archive_past_outings` command |
| Images | EXIF-stripping resize on upload, 480 px thumbnails, captions (`alt_text`) shown in the carousel, and a reorder editor (drag or number inputs). The `generate_thumbnails` command backfills existing photos |
| Engagement | In-app `Notification` with optional email, `ActivityComment`, and `voting_mode` (single, multiple, or ranked with Borda points) |

The existing 197 tests still pass, and 105 new tests were added (302 total). The dev database was backed up, migrated, and thumbnails were backfilled for its 4 photos.

## Decisions and why

1. **One migration for the schema, plus a separate data migration.** All the new fields have safe defaults or are nullable, so `makemigrations` didn't need to ask for defaults. The profile backfill (0015) is kept separate so that it's easy to review and can be reversed (`noop`).
2. **Search uses `icontains` and `Exists`, not full-text search.** SQLite has no portable FTS through the ORM, and the data set is a small circle. Activity matches use `Exists(...)` instead of a join, so the list's `Count` annotations aren't inflated and no `distinct()` problems arise. Every filter runs on top of `visible_to()`, so search can't reveal private outings. Invalid filter values are dropped instead of raising errors, because a search box shouldn't fail.
3. **The date filter tests for overlap.** A multi-day outing matches if any of its days falls in the range (`Coalesce(end_date, proposed_date) >= from` and `proposed_date <= to`).
4. **Start times are wall-clock times in `TIME_ZONE` and exported as *floating* ICS times.** There's no per-user time zone yet. A floating time shows at the same clock time in every calendar, which matches what the organizer typed. `DJANGO_TIME_ZONE` was added so the server (and therefore reminders) can match the circle's time zone. One-day timed events last 2 hours. Multi-day timed events run until midnight after the last day.
5. **Reminders work two ways: an ICS `VALARM` and an in-app notification from a command.** There's no task queue, and adding Celery or a scheduler would break the "no extra dependencies" rule. `send_outing_reminders` is idempotent: `reminder_sent_at` is set once and reset when the date, time, or reminder changes. Run it from cron or Task Scheduler every few minutes.
6. **Geocoding is opt-in and runs once at save time, following the short-link resolver's pattern.** Turning it on sends the typed place text to a third party, so it is off by default and documented in `.env.example`. Safeguards:
   - https only, and the URL comes from settings;
   - one request with a timeout and a 256 KB response cap;
   - results are range-checked and rounded to 6 decimals;
   - failures return `None`, so saving never fails because of geocoding.
   Geocoding runs only for `kind == "place"` with no coordinates of its own. `coordinates_source` records where the coordinates came from, so the map can mark geocoded pins as "approximate" and the offline sync command doesn't erase them. The backfill sleeps 1 s between lookups to respect Nominatim's usage policy.
7. **Profiles are created by a `post_save` signal, and the template filter falls back to the username.** Creating profiles lazily would need a `get_or_create` everywhere a name is shown. The signal plus the 0015 backfill guarantees a row exists, and `display_name()` still falls back to the username when a profile is missing (for example, fixtures loaded with `raw=True`).
8. **Friendships use one row per pair, and declining deletes it.** A single directed row avoids having two rows that disagree. A request sent in reverse accepts the existing one, which is what both people want. Deleting on decline lets people try again later. In a small circle that matters more than blocking spam, and blocking can be added later if needed.
9. **Invite form: friends checkboxes plus the username field.** The username field is now optional, but at least one invitee is required. The list page's invite modal (username only) still works unchanged. Friends are offered only if they aren't already members, and the queryset limits checkbox choices to the inviter's friends, so a forged POST can't invite non-friends.
10. **Status and archive are separate.** Status records the plan's progress, while archiving is housekeeping. `completed` requires the outing to have started. Archiving is allowed only for past or completed outings, and archived outings become read-only for planning: no new activities, votes, rankings, comments, or join requests. Owners can unarchive. Archived outings are hidden from the default list and from the map.
11. **Uploads are processed during form validation.** Re-encoding through Pillow applies the EXIF orientation and **drops all metadata**, including camera GPS, which is a real privacy issue for a social app. Images larger than 2048 px are downscaled. Animated GIF and WebP files are stored unchanged, because re-encoding them would lose frames. Processing failures become form errors.
12. **Thumbnails are stored as a second `ImageField` next to the photo (`<uuid>_thumb.<ext>`).** Keeping them in the same folder means the existing empty-folder cleanup still works, and `media_files()` now covers thumbnails so deletes stay complete. `thumbnail_url` falls back to the original image, so photos without thumbnails still display (the command backfills them).
13. **Photo reordering works without JS.** Each card has a numbered position input, and native HTML5 drag-and-drop simply rewrites those numbers, with no library. The server sorts by the submitted number, breaks ties by the current order, and renumbers from 0, so bad or missing input can't corrupt the order.
14. **One `notify()` function handles every notification.** It skips the actor, removes duplicate recipients, and uses `bulk_create`. Email is triple-gated (site setting, member opt-in, and an email address) and sent on commit, so a rolled-back action never sends mail and a mail failure never breaks a request. Notification URLs are stored as site-relative paths and checked again before redirecting. Opening a notification is a POST, because it marks it as read.
15. **Comments are visible only to participants.** Activities are visible to anyone who can see the outing, but discussion is a conversation among the people going. Only the author or the organizer can delete a comment.
16. **Voting modes reuse `ActivityVote` with a nullable `rank`.** Single and multiple votes leave `rank` null, and ranked ballots set it from 1 to `MAX_RANK`. A check constraint keeps the rank positive. Scores come from a `Subquery` so they can't be inflated by other joins. Ranked scoring uses Borda counts because they reward broad support, are easy to explain, and are easy to compute in SQL. Changing the voting mode clears that outing's votes, because ballots from another mode mean something different, and the organizer is told how many were cleared.
17. **Fixed a stale hygiene test.** `test_git_would_not_track_secrets_or_runtime_files` asked only `git add --dry-run`, which is empty once everything is committed, so it failed on a clean tree. It now checks tracked files ∪ would-be-staged files.

## Verification

- `manage.py check` and `makemigrations --check` report no issues. Migrations 0014 and 0015 were applied to `db.sqlite3` after a backup was taken.
- `manage.py test`: **302 tests pass**.
- Read-only smoke test on the real dev database: the list (with filters), map, friends, notifications, profile, profile edit, detail, `.ics`, and edit pages all return 200. 3 profiles were created for the 3 existing users, and `generate_thumbnails` made 4 thumbnails.

## Known limitations and follow-ups

- No per-user time zones. All times use `DJANGO_TIME_ZONE`.
- Reminders need an external scheduler to run `send_outing_reminders`.
- Search is case-insensitive substring matching. Consider PostgreSQL full-text search when moving off SQLite.
- Notifications aren't paginated (the newest 100 are shown) and are never pruned.
- Friend requests can be re-sent after a decline, and there's no blocking yet.
- Gallery photos added through the admin don't get thumbnails until `generate_thumbnails` runs.
- Email copies use the configured mail backend (console by default), so production needs a real SMTP setup.
