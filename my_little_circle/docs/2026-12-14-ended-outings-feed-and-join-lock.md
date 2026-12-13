# Ended outings: out of the feed, closed to new people (2026-12-14)

Plan: `2026-12-14-ended-outings-feed-and-join-lock-plan.md`.

> Updated the same day: the Show filter on the main list described below was removed and Status and Show moved to My outings. See `2026-12-14-discovery-filters-and-ended-outing-locks.md`. The rule and the locks still apply.

## What was built

**One rule.** An outing has ended when its status is Completed, or its last day (end date, else the date) is before today. The last day itself still counts as current.

**The main list shows what's still on.** All, Public and Private leave ended outings out. Filters → Show brings them back:

| Show | `show=` | Lists |
|---|---|---|
| Current (default) | `active` | Not ended, not archived |
| Ended (new) | `ended` | Ended, not archived, most recent first |
| Archived | `archived` | Archived, as before |
| Current, ended and archived | `all` | Everything |

When nothing current matches a search but ended outings do, the empty page links to them ("See 2 ended outings").

**Nobody new can join an ended outing:**

| Path | Once ended |
|---|---|
| Request to join | Button replaced by an `Ended` or `Completed` notice; a direct POST gets a message and creates nothing |
| Invite | Buttons removed; the page explains and links to the edit page and "Plan the next meetup"; a POST is refused |
| Approve a request | Button disabled with the reason; a direct POST is refused and the request stays pending. Declining still works |

Outings whose date has passed now show an `Ended` badge instead of `Planned` or `Confirmed`. Everything is in English, Malay and Simplified Chinese.

## Decisions

**The rule lives in one place.** `Outing.is_ended` for one outing, `OutingQuerySet.ended()` / `not_ended()` for lists, with a test that they agree. Memories, archiving and My outings already had their own copies; they now use these. Nothing is stored, so there is no migration, and setting an outing back to Planned or moving its date reopens it at once.

**`show=ended` rather than a separate `include_ended=1`.** The Show filter already chose between current and archived outings. A second switch would allow combinations that contradict each other.

**`show=all` now includes ended outings**, and its label says so. `show=active` keeps its name but no longer includes them.

**Status = Completed switches Show to Ended.** Nothing completed is current, so that filter would otherwise always come back empty. The Show box reflects the switch.

**My outings is unchanged:** Upcoming and Past / History. `show=ended` there opens Past.

**Approvals are locked too.** The brief names requests and invitations. Approving is how a request adds someone, so leaving it open would be a way round the lock.

**Order of messages.** Archived first, then your own outing or invitation, ended, RSVPs closed, full. Someone already approved or declined still sees that. Someone pending is told the outing has ended, because nobody can approve them now.

**The same rule elsewhere.** An outing completed early no longer appears as upcoming on the map, on circle pages (it moves to Past meetups) or under "is organizing" on profiles. Profiles also stop listing outings whose date has passed.

**Invitations and approvals check on a freshly locked row**, as with capacity.

## Effects to know about

- Someone who turned up without being on the list can't be added afterwards, so they can't add to Memories. If the last day hasn't passed, the organizer can set the status back to Planned and add them. After that, the only way is to move the date to today or later, and the edit form won't accept a past date again.
- Existing members keep everything: they can be removed, and Memories, chat and comments work as before.
- Django admin can still add people to an ended outing.

## Verification

- Full suite: 975 tests pass. `test_ended_outings.py` is new; `test_my_outings`, `test_capacity` and `test_full_translation` were updated.
- Browser, on a scratch database: feed, ended list, empty search, ended and completed pages (signed out, visitor, organizer), requests, invite and My outings at 320, 390, 768 and 1280 px in three languages, with no sideways scrolling or script errors.
