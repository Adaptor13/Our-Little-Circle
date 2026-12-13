# Plan: ended outings leave the feed and stop taking people

Decision log: `2026-12-14-ended-outings-feed-and-join-lock.md`.

## What exists

The rule "Completed, or the last day is before today" is already in the code three times: `Outing.memories_unlocked`,
`can_archive()` and `OutingQuerySet.finished()` (which adds archived, for My outings). The main list ignores it, and so
do `join_outing`, `review_join_request` and `invite_member`.

## One definition

- `Outing.is_ended`, with `memories_unlocked` and `can_archive()` defined from it.
- `OutingQuerySet.ended()` and `not_ended()`, exact complements (no date = not ended).
  `finished()` becomes ended or archived; `unfinished()` becomes active and not ended.
- No migration.

## Feed

`show` (Filters → Show) gains a value; the others keep their names:

| `show` | Main list |
|---|---|
| `active` (default, "Current") | not ended, not archived |
| `ended` (new) | ended, not archived |
| `archived` | archived, as before |
| `all` | everything |

- Choosing Status = Completed while Show is Current switches to Ended, since nothing completed is current.
- If nothing current matches but ended outings do, the empty page links to them.
- My outings keeps Upcoming / Past. `show=ended` there opens Past.
- The map, circle pages ("Coming up") and profiles use the same rule, so a completed outing isn't "upcoming" there.

## Locks

- `accepts_join_requests` is False once ended. `join_outing` refuses with a message; approved or declined people
  still get their own message.
- `InviteMemberForm` refuses, which covers the page and the card pop-up.
- `review_join_request` refuses approvals too: approving is how a request adds someone. Declining still works.
- Archived, owner and 404 rules come first, as now.

## Templates

`_status_badge.html` says Ended instead of Planned/Confirmed once the date has passed. `_full_notice.html` becomes
`_closed_notice.html` (ended, else full). Join and invite buttons disappear; a status notice takes their place.

## Tests

New `test_ended_outings.py`; updates to `test_my_outings`, `test_capacity`, `test_memories` and the translation crawl.
