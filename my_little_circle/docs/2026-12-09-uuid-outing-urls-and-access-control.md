# 2026-12-09: UUID outing URLs and direct-URL access control

## Problem

Outing URLs used the sequential integer primary key (`/1/`, `/2/`, `/outings/2/invite/`). Anyone could count up through them to find outings, and could tell how many exist. The views already enforced visibility and membership. But some places still exposed integer IDs, there was a gap in the planning views (below), and there were no tests that tried every outing endpoint by typing its URL directly.

## What changed

- **`Outing.public_id`**: `UUIDField(default=uuid.uuid4, editable=False, unique=True)`. Uniqueness gives it an index.
  - Every outing route now uses `<uuid:public_id>`. `Outing.get_absolute_url()` returns `/<uuid>/`.
  - The integer `id` **stays the primary key**, so foreign keys, admin, queries and `media/outing_images/<id>/` folders are unchanged.
- **Integer IDs removed from everything public:**
  - URL patterns, view redirects and `{% url %}` tags.
  - The `?expanded=` list parameter and the `vote_activity` redirect.
  - Map point JSON (`id`, `url`) and `data-outing-id`.
  - DOM ids such as modal and carousel ids.
  - The `.ics` `UID` (now `outing-<uuid>@host`).
  - Links in reminder notifications.
  - `admin.py` shows `public_id` (read-only) and can search by it.
- **Planning needs visibility too:** `Outing.objects.plannable_by(user)` = `participating(user)` ∩ `visible_to(user)`, with `outing.can_plan(user)` as the per-instance version.
  - It is used by `activity_create`, `rank_activities`, `vote_activity` and `comment_create`.
  - Before, a member whose join request was approved kept planning access after the outing switched from public to private. They could not open the detail page, but could still load the suggest form (which shows the title) and POST votes, ranks and comments.
- **Old integer URLs return 404.** We deliberately did not add a redirect from `/<int>/` to the UUID, because that would reopen enumeration. Old bookmarks and shared links break, and in-app notification links are migrated (below).

## Migrations

These follow Django's recipe for adding a unique field to a table that already has rows. A callable default on `AddField` is evaluated **once**, which would give every existing row the same UUID and fail the unique constraint.

| Migration | What it does |
|---|---|
| `0016_outing_public_id_add` | Adds `public_id` as nullable, with no default or unique constraint |
| `0017_outing_public_id_backfill` | `RunPython`: a fresh `uuid4()` per row, `bulk_update` in batches of 500. Reverse is a no-op |
| `0018_outing_public_id_unique` | `AlterField` to non-null, unique, `default=uuid.uuid4`. SQLite rebuilds the table |
| `0019_notification_urls_public_id` | Rewrites stored `Notification.url` (`/12/#activities`, `/outings/12/requests/`) to the outing's UUID. Reverse rewrites it back |

Verified on a copy of the real `db.sqlite3`: 5 outings got 5 distinct, non-null UUIDs. Notification links such as `/17/#activity-3` became `/<uuid>/#activity-3`. Migrating back to 0015 restored the integer links, and migrating forward again worked.

## Who can reach which outing endpoint

Unauthorized users get **404**, never 403, so the existence of a private outing isn't revealed. Anonymous users hitting login-required views are redirected to login.

| Endpoint | Rule |
|---|---|
| detail, `calendar.ics` | `can_view` (public, owner, invited) |
| edit, delete, image delete, gallery update, status, archive, join requests list/review, invite, remove member | owner only (`public_id=…, owner=request.user`). Image and join request are scoped to that outing |
| suggest activity, rank, vote, comment | `plannable_by` (participant who can still view) |
| join | public outings only, never archived |
| activity delete, comment delete | owner of the outing, or the author |

`outings/tests/test_public_ids.py` covers this:
- A stranger hits every outing route (GET or POST, with mutating data) on a private outing and always gets 404, and nothing changes.
- Anonymous users get a login redirect, or 404 on detail and ics.
- Invited non-owners get 404 on owner routes.
- An approved member is locked out after the outing turns private.
- Integer, malformed and unknown UUID URLs return 404.
- Rendered pages contain no `/<pk>/` links.

`test_migrations_public_id.py` runs the real migrations from 0015 to 0019 on legacy rows.

## Trade-offs

- **`.ics` UID changed**, so a calendar that re-imports an outing treats it as a new event. This is acceptable because the old UID leaked the sequential ID.
- `cover-tone-{{ outing.pk|mod:5 }}` still uses the pk. It is cosmetic and reveals only pk mod 5.
- Activity, comment, image, join request and notification ids are still integers. They are not outing IDs, and every route that takes one already filters by owner, participant or recipient.

## Deploying to PythonAnywhere

1. Back up the database: `cp db.sqlite3 db-backup-pre-uuid-2026-12-09.sqlite3`. The `*.sqlite3` rule in `.gitignore` covers this name.
2. `git pull`
3. `python manage.py migrate` (applies 0016–0019).
4. `python manage.py check`, then reload the web app from the Web tab.
5. Tell members that old bookmarked outing links no longer work. The notification links in the app still work.
