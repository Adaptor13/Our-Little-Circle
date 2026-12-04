# 2026-12-05 — Completion build

Decision log for the work that finished Our Little Circle's core workflows, media handling, access control, and tests.

## Starting point

The app already had the models (Outing, OutingImage, Activity, ActivityVote, JoinRequest), migrations 0001–0010, and views for listing, creating, deleting, joining, inviting, and voting. A review found these gaps:

| Area | Problem |
|---|---|
| Media | `banner_image` had a widget but wasn't in `OutingForm.Meta.fields`, so banners could only be uploaded through the admin. Deleting an outing left its gallery files on disk. |
| FilePond | Every `.filepond` input was set up with `allowMultiple: true`. CDN versions weren't pinned (the CSS and JS could come from different releases). There was no client-side type or size check. |
| Dates | The `min` date attribute was calculated once at import time, so it went stale after midnight. Proposed date was optional even though the UI always shows it. The past-date rule would have blocked editing any outing that had already happened. |
| Workflows | There was no way to edit an outing, manage the gallery, remove a member, remove an activity, or withdraw a vote. |
| UX | `?expanded=` was never passed to the list template. The "mine" filter was lost after voting. Errors from the invite modal re-rendered the list without its filter. The messages framework was installed but never shown. |
| Code | `outing_create` had `@login_required` twice. The `outing_detail` route was listed twice. Permission `Q(...)` filters were copied across four views. |
| Quality | `tests.py` was empty. The README told users to activate the venv from the wrong path. There was no `requirements.txt`. |

## What was completed

- **Models:** added an `OutingQuerySet` with `visible_to()` and `participating()`, and instance helpers `is_owner`, `is_invited`, `is_approved`, `is_participant`, `can_view`, `participants()`, `remaining_gallery_slots()`, and `media_files()`. Added status and visibility constants. Added `Activity.suggested_by` and `Activity.created_at` (migration **0011**, written by hand).
- **Forms:** banner upload plus gallery validation (extension whitelist, 5 MB cap, Pillow verification, and a 5-photo cap that counts existing photos). Date rules that work for editing. Duplicate-name check for activities. Invites now reject people who are already approved members.
- **Views:** new `outing_update`, `outing_image_delete`, `activity_delete`, and `remove_member`. The detail page was rebuilt with votes, participants, and organizer tools. Voting now toggles. Invitations auto-approve pending requests. A safe `next` redirect was added. Every mutation shows a message.
- **Templates:** shared create/edit form with a preview of the current banner, a remove checkbox, and gallery management. New detail layout. Pinned FilePond setup that configures each input separately. Message alerts.
- **Admin:** all five models are registered, with inlines for images and activities.
- **Settings:** upload memory and file-count limits, and `MESSAGE_TAGS` so Django's "error" level renders with Bootstrap's "danger" style.
- **Tests:** 79 tests in `outings/tests/` covering models, forms, the access matrix, and end-to-end flows.
- **Docs:** README rewritten, CLAUDE.md added, and this log.

## Decisions and why

1. **Kept function-based views.** The existing code uses FBVs consistently. Switching to class-based views would have added churn without any functional gain.
2. **Permissions live in one queryset and model helpers.** The same visibility and participation logic was copied in four places, and the list page and detail page had already started to disagree (the detail page ignored approved members). One source of truth makes the rules testable and consistent.
3. **Private outings return 404, not 403.** A 403 would confirm that a private outing exists at that ID. Owner-only actions use the same lookup pattern, `get_object_or_404(..., owner=request.user)`.
4. **FilePond uses `storeAsFile: true` instead of a server "process" endpoint.** Files arrive in the normal multipart POST, so all validation stays in Django forms with no temporary-upload table, no orphan cleanup job, and no extra CSRF-protected API. The trade-off is that a failed submit loses the selected files, because browsers never let pages refill file inputs. The form now says so. A `process`/`revert` endpoint is a possible later upgrade.
5. **Client-side checks are only for convenience.** The FilePond type and size plugins reflect the server rules so users get quick feedback. `forms.py` checks everything again, including Pillow decoding.
6. **Files are deleted on commit.** File removal is registered with `transaction.on_commit`, so a rolled-back delete never leaves rows that point at missing files. Empty `outing_images/<id>/` folders are removed afterwards.
7. **Proposed date is required in the form, not the database.** Making the column `NOT NULL` would have needed a data migration and a guess for any old rows without a date. Validating at the form level gives the same guarantee for all new and edited outings with no risk to existing data.
8. **The past-date rule applies only when the date is new or changed.** Without this, nobody could fix a typo in an outing that had already happened.
9. **One vote per outing is enforced in the view, inside a transaction.** A database constraint can't easily express "one vote per (user, outing)", because the outing is reached through the activity. The view deletes any other vote in the same transaction it creates the new one. The existing (activity, user) unique constraint still prevents double votes. Clicking your current vote again withdraws it.
10. **Removing a member also removes their votes.** Otherwise tallies would include people who are no longer part of the outing.
11. **Inviting someone auto-approves their pending join request.** Both actions mean the organizer wants that person in, and leaving the request pending would show stale data.
12. **Migration 0011 was written by hand.** `auto_now_add` on a table that already has rows makes `makemigrations` ask for a default interactively. The hand-written migration uses `timezone.now` with `preserve_default=False`. The database was backed up before migrating.
13. **Each test gets its own temporary `MEDIA_ROOT` (via `_pre_setup`).** SQLite reuses primary keys after each test rolls back, so a folder shared across a test class mixed files from different tests under the same `outing_images/<id>/` path and caused a false failure. `_pre_setup` runs even when a subclass overrides `setUp()` without calling `super()`.
14. **CDN assets are pinned to exact versions** (Bootstrap 5.3.3, FilePond 4.32.7, and specific plugin versions) so a new upstream release can't silently break uploads. All URLs were checked and returned HTTP 200.

## Verification performed

- `manage.py check` and `makemigrations --check` reported no issues. Migration 0011 was applied to `db.sqlite3`.
- `manage.py test outings`: 79 tests passed.
- A Playwright browser run against `runserver`:
  - Two users registered.
  - A private outing was created with a banner and 2 gallery photos through the FilePond widgets.
  - After a reload, all three images loaded from `/media/…` with HTTP 200.
  - A member was invited and suggested an activity.
  - Voting worked, the vote survived a reload, and clicking again withdrew it.
  - On a public outing, a join request was sent and approved, and the participant list updated.
  - Both outings were deleted through the confirmation modal, and their banner and gallery files were removed from disk.
  - The only console errors were a missing `/favicon.ico` (now fixed with an inline SVG icon) and one bad URL in the test script itself.
- All smoke-test users and outings were removed afterwards.

## Known limitations

- `SECRET_KEY` and `DEBUG = True` are hard-coded and only suitable for development.
- Media is served by Django only while DEBUG is on. Production needs a web server or object storage.
- Bootstrap and FilePond come from the jsDelivr CDN, so the UI needs internet access.
- Rejected users can't send a new join request unless the organizer invites them.
