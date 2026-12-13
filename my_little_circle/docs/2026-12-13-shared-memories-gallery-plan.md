# Shared Memories gallery: architectural plan (2026-12-13)

## What exists today

- `Outing.banner_image` is the cover. `OutingImage` (image, thumbnail, `alt_text` caption, `position`) is the gallery, at most 5 per outing.
- Only the organizer can add gallery photos, through `OutingForm.outing_images` on three pages: create, create from a circle, and edit.
- The edit page also has the caption, drag-to-reorder and remove grid (`outing_gallery_update`, `outing_image_delete`, owner only).
- Anyone who can view an outing sees its photos. With no banner, the gallery is the detail page's cover, and the **first photo is the list card cover**, even when there is a banner.
- Validation is shared and good: `MultipleImageField` → extension, 5 MB, Pillow, then `optimise_upload()` (EXIF/GPS removed). Files are removed by `delete_files_on_commit()`.

## Target

| | Banner | Memories |
|---|---|---|
| What | One cover image | Shared album, up to 20 photos |
| Who adds | Organizer | Every participant |
| Where | Create and edit forms | Outing page |
| When | Any time | Once the outing is completed or over |
| Who sees it | Everyone who can view the outing | Participants |

## Data

`OutingImage` stays (files, thumbnails and existing rows are untouched) and gains `uploaded_by` (FK to user, null, `SET_NULL`, so a photo survives its uploader's account).

Migration `0026` adds the field and sets it to the outing's owner on existing photos. Only owners could upload before, so that is a fact, not a guess.

The limit is the setting `MEMORIES_MAX_PER_OUTING` (environment variable, default 20). One upload takes at most 10 photos.

## Unlock rule: computed, never stored

```python
memories_unlocked = status == COMPLETED or is_past      # is_past: (end_date or proposed_date) < today
can_add_memories(user) = memories_unlocked and not archived and can_plan(user)
```

No "unlocked" column and no signal means nothing to undo: moving the status back to Planned simply makes the rule false again. No code path deletes photos on a status or date change.

`status_error()` already refuses Completed before the outing's first day. That rule stays. The rollback case is therefore an outing that starts today, or is mid-way through several days; both are tested. The unlock rule itself looks only at the stored status, so it also holds for a future-dated completed row.

## Permissions

| Action | Who | Outing state |
|---|---|---|
| See | Participants who can view the outing (`can_plan`) | Any |
| Add | Same | Unlocked and not archived |
| Edit caption | Uploader or organizer | Not archived |
| Delete | Uploader or organizer | Any (people can always take their own photo down) |

- Everyone else gets **404**, as on every planning route.
- **Participants only, like comments and chat.** The old gallery was the organizer's choice of public pictures. These are guests' snapshots of each other, and a public outing is readable by strangers. For the same reason list cards and the page cover use the banner only.
- Archived outings stay read-only.

## Routes (`outings/memory_views.py`, all POST + login)

- `/<uuid>/memories/add/` → `outing_memory_add`
- `/<uuid>/memories/<id>/caption/` → `outing_memory_caption`
- `/<uuid>/memories/<id>/delete/` → `outing_memory_delete`

They replace `outing_gallery_update` and `outing_image_delete`. Photo ids are scoped by outing. Every response redirects to `#memories` with a message, so it all works without JavaScript.

## UX

- **Create and edit:** the Photos section becomes Cover, with the banner only and one line saying where memories go. The gallery editor is removed.
- **Outing page, locked:** a short note saying when it opens. Photos already uploaded still show.
- **Outing page, unlocked:** the album moves above the activity ideas: FilePond uploader, optional caption for the batch, and a grid with each photo's caption and uploader. A photo opens in a full-size viewer (the existing carousel in a modal); without JavaScript it opens the image file.
- Manual reordering goes. Its purpose was choosing the cover, which is now the banner. Photos show in upload order.

## Affected files

Models, migration 0026, forms, views, `circle_views.py`, new `memory_views.py`, urls, settings + `env.py` + `.env.example`, admin; templates `outing_form`, `outing_detail`, `outing_list`, `_gallery_carousel`, new `_memories`; `app.css`, `app.js`; both `.po`/`.mo` catalogs.

## Tests

- **Move:** gallery tests in `test_forms`, `test_flows`, `test_images`, `test_models`, `test_views_access`, `test_public_ids` to the new form and routes.
- **New `test_memories.py`:** status unlock, date unlock (end date, single day, today is still locked), rollback keeps rows and files, each role's upload, uploader/organizer/other for caption and delete, limits, validation and EXIF, file cleanup, visibility, migration backfill, create and edit forms ignoring gallery files.
- **Pseudo-locale crawl:** gains album photos, so the new text is checked.
