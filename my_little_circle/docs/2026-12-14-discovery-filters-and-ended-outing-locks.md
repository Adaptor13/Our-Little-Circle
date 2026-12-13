# Discovery filters, My outings filters, ended-outing locks (2026-12-14)

Plan: `2026-12-14-discovery-filters-and-ended-outing-locks-plan.md`. Builds on `2026-12-14-ended-outings-feed-and-join-lock.md` and replaces its Show filter on the main list.

## What was built

**Outings (All / Public / Private) lists only what's still on.** Ended and archived outings are never there, and the filters are Place, Activity, From and To.

**My outings has Status and Show**, next to the same four filters:

| Filter | Options | Default |
|---|---|---|
| Status | Any status, Planned, Confirmed, Completed | Any status |
| Show | Active, Archived, All | Active on Upcoming, All on Past / History |

**Locks on ended outings** (Completed, or last day before today) are the ones built earlier today: no join requests, invitations or approvals, checked on the server, with a translated message and an `Ended` or `Completed` notice in place of the button. They needed no change; their tests still run.

## Decisions

**The form drops the two fields outside My outings**, rather than the template hiding them. Old links such as `/?show=ended` or `/?status=confirmed` therefore show the normal list instead of an error or a filter nobody can see.

**"By default" became "always" on the main list.** With Show gone there is no control to bring ended outings back, and a hidden parameter would only confuse.

**Active means "not archived".** Upcoming and Past already separate what's over, so the Ended option was removed.

**Past / History defaults to All.** Outings are archived automatically 30 days after they end. With Active as the default, the history would keep emptying itself.

**Completed and Archived open Past / History**, because Upcoming can never contain either. The Upcoming tab drops those two choices, so it always leads back.

**On Upcoming, All shows the same as Active.** Archived outings count as history, so there are none to add.

**A main-list search with no result points to your own history** ("See 1 match in Past / History") when it has matches. It replaces the "See ended outings" link and only ever counts outings you organized or joined.

## Effects to know about

- Ended public outings can't be browsed any more by people who weren't part of them. Their direct links still work.
- Voting from a card returns to the list without the Status and Show choices, as it already did for the other filters.
- No migration.

## Verification

- Full suite: 977 tests pass. `test_ended_outings`, `test_my_outings`, `test_search_filters`, `test_landing`, `test_memories` and `test_full_translation` were updated.
- Browser, on a scratch database: the main list and My outings with filters open, at 320, 390, 768 and 1280 px in three languages, with no sideways scrolling or script errors. Switching views and tabs, and a direct join POST on an ended outing, behaved as described.
