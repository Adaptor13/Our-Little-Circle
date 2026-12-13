# Plan: Memories gallery + My outings history

Companion to `2026-12-13-memories-gallery-and-outing-history.md` (the decision log).

## 1. Where things stand

| Brief | State at inspection |
|---|---|
| Banner only on create/edit, Memories album, unlock rules, safe rollback, uploader/organizer permissions, 20-photo cap, cleanup, translations, tests | **Already built and committed** (`8d62e25`, migration 0026). Plan: `2026-12-13-shared-memories-gallery-plan.md`. Re-check against this brief, don't rebuild |
| My outings includes outings you attend | Missing: `visibility=mine` filters on `owner=user` |
| Upcoming / Past switcher | Missing |
| Role badge on cards | Exists (`Organizer` / `Going`), but never visible as "Going" on My outings. Needs tests |
| A way from a past card to its Memories | Missing |

## 2. Models and migrations

No new fields and **no migration**. Two helpers on `OutingQuerySet`:

- `finished(today)`: last day before today, **or** status Completed, **or** archived.
- `unfinished(today)`: the exact complement, including outings with no date.

The first two conditions are the Memories unlock rule, so an outing moves to Past on the day its album opens.
`upcoming()` / `past()` stay as they are (map, circles): they are date-only and skip undated outings.

## 3. Filter form (`OutingFilterForm`)

- "Mine" becomes `plannable_by(user)` (participant **and** still able to view), used as a `pk__in` subquery so it
  can't disturb the list's `Count` annotations.
- New GET field `when` = `upcoming` (default) or `past`. Ignored unless `visibility=mine`.
- `show` (Current / Archived): on Past the default is "Current and archived", because `archive_past_outings`
  archives everything after 30 days and history would otherwise empty itself. `show=archived` on Mine opens Past.
- `filter(..., when=)` lets the view count the other tab with the same filters.

## 4. View and templates

- `outing_list`: `view_tabs` (label, URL keeping the filters, count), ordering (Upcoming soonest first with undated
  last; Past most recent first), `memory_count` annotation, `clear_url` that stays on My outings.
- `outing_list.html`: switcher as plain links (no JS), hidden `when` in the filter form, empty states per tab,
  a Memories / Add photos button on finished cards.
- `vote_activity`: keep `when=past` in the fallback redirect.
- `All` / `Public` / `Private` / `Mine` keep their URLs and behaviour.

## 5. Permissions

Nothing new is readable. Mine is a subset of `visible_to()`. An approved member of an outing that later turned private
isn't listed (the page is a 404 for them). `memory_count` is rendered only for participants.

## 6. Tests

New `test_my_outings.py`: who is included, role badges, the finished/unfinished split and its boundaries, archived
history, ordering, filters on both tabs, tab links and counts, navigation between All/Public/Private/Mine, vote
redirect, Memories button. Update `test_landing` and `test_full_translation`. Existing `test_memories` covers the album.
