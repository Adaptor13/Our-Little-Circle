# Shared Memories gallery (2026-12-13)

Plan: `2026-12-13-shared-memories-gallery-plan.md`.

## What was built

- **Planning and remembering are separate.** The create, create-from-a-circle and edit forms take one optional **banner** (the cover). The gallery uploader and its editor are gone from them.
- **Memories**, a shared album on the outing page. Once it opens, the organizer, invited members and approved join requesters can add photos there, up to 10 at a time and 20 per outing, with an optional caption for the batch.
- Each photo shows its caption and who added it. The uploader or the organizer can change the caption or delete it.
- A photo opens in a full-size viewer. Without JavaScript it opens the image file, and adding, captioning and deleting still work.
- Everything new is in English, Malay and Chinese.

## Decisions

**Two ways to open, worked out every time.** `Outing.memories_unlocked` is `status == COMPLETED or is_past`, where `is_past` means the end date (or the only date) is before today. The status covers "we're done early"; the date covers organizers who never press the button. An outing that ends today opens tomorrow, unless it is marked completed.

**Rollback can't lose photos, because nothing is stored.** There is no "unlocked" column, signal or cleanup job. Changing Completed back to Planned, or moving the date, only makes the rule false: the form disappears, uploads are refused, and photos and files stay. Uploaders can still fix or remove their own photos while it is closed. Completing it again brings the form back.

**Completed still can't be set before the first day.** `status_error()` has always refused that, and this feature doesn't need it relaxed. The realistic accident is an outing starting today or already under way. Edit-form date changes and future-dated completed rows (possible through the admin) are tested too.

**Participants only.** Memories follow the same rule as comments and chat (`can_plan`), and everyone else gets 404. The old gallery held pictures the organizer chose to publish; these are guests' snapshots of each other, and public outings can be read by strangers. This has two visible effects:
- Strangers no longer see photos on public outings.
- List cards and the page cover use the banner only. An outing with photos but no banner now shows the placeholder cover.

**`uploaded_by` is nullable with `SET_NULL`.** A deleted account must not take the group's photos with it; such photos say "Added by a former member". Someone removed from the outing also keeps their photos in it, and the organizer can delete them.

**Migration 0026 credits existing photos to the organizer.** Only organizers could upload before, so this is accurate.

**20 per outing, 10 per upload.** The first is the `MEMORIES_MAX_PER_OUTING` environment variable. Lowering it never removes photos. The free space is counted again under a lock when saving, so two people uploading together can't exceed it. `DATA_UPLOAD_MAX_NUMBER_FILES` went from 10 to 30, so picking a few too many gives a message instead of a bare 400.

**Archived means no new photos or captions, but deletion still works.** Anyone should be able to take down a picture at any time.

**Reordering was removed.** It existed to choose the cover, which is now the banner. Photos stay in the order they were added (`position` is kept).

**No notification per upload**, as with chat messages.

## Unchanged

JPG, PNG, GIF or WebP, 5 MB each, Pillow check, metadata stripping, thumbnails, FilePond checks, and `delete_files_on_commit()` for photos and whole outings.

## Known limits

- Files under `/media/` are readable by anyone who has the exact URL. Photo names are random UUIDs, so they can't be guessed, but a copied link works outside the group.
- Animated GIF and WebP files are stored as uploaded, so any metadata in them stays. This was already the case; it matters more now that guests upload.

## Tests

`test_memories.py` covers opening by status and by date, rollback through the status button and the edit form, each role's permissions, limits, validation, file cleanup, visibility and the migration. The older gallery tests moved to the new form and routes.
