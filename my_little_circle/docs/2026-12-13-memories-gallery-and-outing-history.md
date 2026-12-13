# Memories gallery and My outings history

Plan: `2026-12-13-memories-gallery-and-outing-history-plan.md`. Finished on 2026-12-14; the file carries the date the brief asked for.

The brief had two halves. The **Memories gallery** was already built and committed the day before (`8d62e25`), so it was checked against the brief rather than rebuilt. Its decisions are in `2026-12-13-shared-memories-gallery.md`. This log covers the second half, **My outings**.

## What was built

- **My outings lists everything you're part of:** outings you organize, were invited to, or were approved to join. Each card says `Organizer` or `Going`.
- **An Upcoming / Past / History switcher** with a count on each side. Upcoming is the default and runs soonest first (no date last). Past runs most recent first.
- **Search and Filters work on both sides.** Switching sides keeps them. If nothing matches on one side but something does on the other, the empty page links to it.
- **Straight to the photos:** cards for finished outings have a `Memories (3)` button, or `Add photos` while the album is empty.
- Card dates show the year when it isn't this year.
- All / Public / Private still filter the main list at `/`, and Mine still opens My outings.

## Decisions

**Past starts when Memories opens.** `OutingQuerySet.finished()` is "last day before today, or Completed, or archived". Without archiving, that is exactly `Outing.memories_unlocked`, and a test checks that the two agree. So an outing moves to Past on the day its album opens, and moves back if the organizer undoes Completed. `unfinished()` is the exact complement, so no outing can fall between the two, including those without a date.

**The existing `upcoming()` / `past()` were left alone.** The map and circles use them, and they look at dates only.

**Past includes archived outings.** `archive_past_outings` archives everything 30 days after it ends. If Past hid archived outings, as the main list does, history would empty itself every month. Filters → Show can still narrow it to Current or Archived. Choosing Archived on My outings always opens Past, since nothing archived is upcoming.

**`show` is sent blank on Past when left at its default.** Sending `all` would have followed the user to the main list on switching to All / Public / Private and revealed archived outings there.

**The rule for "attending" is `plannable_by()`.** It requires being a participant *and* still being able to open the outing. Someone approved for an outing that later turned private gets a 404 on its page, so it isn't listed either. Pending and declined requests aren't "going".

**Membership is a `pk__in` subquery.** Joining the member and request tables onto the annotated list risks wrong counts and duplicates.

**The switcher is two links, not tabs with JavaScript.** Each side has its own URL (`/?visibility=mine&when=past`), so Back, bookmarks and no-JS all work. `when` is ignored outside My outings.

**Memories replaces "Suggest an activity" on finished cards**, on every list. Suggesting is still possible from the outing page. Only people on the outing get the button or the photo count.

**"Clear filters" on My outings stays there**, on the same side, instead of going to the main list.

**No migration.** Nothing new is stored.

## Memories, checked against this brief

| Asked for | Where it is tested (`test_memories.py`) |
|---|---|
| Opens on Completed or once the last day has passed | `UnlockRuleTests` |
| Back to Planned keeps every photo and stops uploads | `RollbackTests` |
| Organizer, invited and approved people can upload; others get 404 | `UploadPermissionTests` |
| Only the uploader or organizer can edit or delete | `ManagePermissionTests` |
| File checks, location stripping, 20-photo limit, cleanup | `ValidationTests`, `FileCleanupTests` |
| Banner only on the create and edit forms | `PlanningFormTests` |

**Completed still can't be set before an outing's first day** (an existing rule in `status_error()`). The rollback case therefore applies to outings that have started but not ended. Future-dated Completed rows, possible through the admin, roll back safely too.

## Verification

- Full suite: 906 tests pass. `test_my_outings.py` is new. `test_landing` and `test_full_translation` were updated.
- 8 new strings in Malay and Simplified Chinese; both catalogs are complete.
- Browser, on a scratch database: My outings at 320, 390, 768 and 1280 px in all three languages, with no sideways scrolling or script errors. Switching sides, searching, All / Public / Private / Mine, and opening an album from a past card all behaved.

## Known limits

- No pagination, so a very long history is one long page.
- The main list still shows recently finished outings among upcoming ones, ordered by date, as before.
