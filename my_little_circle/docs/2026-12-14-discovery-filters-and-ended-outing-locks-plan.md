# Plan: discovery filters, My outings filters, ended-outing locks

Decision log: `2026-12-14-discovery-filters-and-ended-outing-locks.md`.

## Starting point

Already built earlier today and kept as is (`2026-12-14-ended-outings-feed-and-join-lock.md`): `Outing.is_ended`, the
querysets `ended()` / `not_ended()` / `finished()` / `unfinished()`, the join, invite and approve guards, the Ended and
Completed notices, and their translations. What changes is where Status and Show live.

## Filters (`OutingFilterForm`)

| | All / Public / Private | My outings |
|---|---|---|
| Fields | Place, Activity, From, To | the same, plus Status and Show |
| Lists | always `active().not_ended()` | Upcoming `unfinished()`, Past / History `finished()` |

- The form removes `status` and `show` unless `visibility=mine`. The template then has nothing to hide, and the
  parameters in an old link are ignored like any unknown one. The `ended` value of `show` goes away.
- Show on My outings is Active / Archived / All, where Active means not archived. Default: Active on Upcoming, All on Past.
- Archived, or Status = Completed, opens Past: Upcoming can never hold either. The Upcoming tab link drops them, so
  it always leads back.

## Views and templates

- `outing_list`: remove the ended link. A search on the main list with no result points to matches in the member's
  own Past / History through the existing `other_tab` button.
- `vote_activity` and `_list_vote_button.html` no longer carry `show`. `_ended_link.html` is deleted.
- Join, invite and approve guards: no change.

## Tests

Rewrite the feed tests in `test_ended_outings`; extend `test_my_outings` with Status and Show on both tabs; update
`test_search_filters`, `test_landing`, `test_memories` and the translation crawl. The lock tests stay.
