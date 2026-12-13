# Plan: optional outing capacity

Decision log: `2026-12-14-outing-capacity.md`.

## What exists

Someone is confirmed when they are the organizer, in `invited_members`, or have an approved `JoinRequest`
(`Outing.participants()`). Five places add people:

| Path | Where |
|---|---|
| Direct invitation (page and card pop-up) | `views.invite_member` |
| Approving a join request | `views.review_join_request` |
| New circle member, automatically | `meetups.auto_invite_new_circle_members` |
| Plan the next meetup | `meetups.plan_next_outing` via `NextMeetupForm` |
| Planning from a circle | `circle_views.circle_outing_create` |

The brief names the first two. The other three would walk straight past a limit, so they are covered as well.

## Model and migration

- `Outing.max_participants`: `PositiveIntegerField(null, blank)`, minimum 2. Migration 0027 only adds the column, so
  existing outings stay unlimited. Back up the dev database first.
- `OutingQuerySet.with_headcount()`: annotates `headcount` with subqueries, so lists need no extra query per card.
- `Outing.confirmed_count` (uses the annotation when present), `is_full`, `spots_left` (None when unlimited).
- `accepts_join_requests` also requires "not full".

Full is worked out each time and never stored: removing someone or raising the limit reopens the outing by itself.

## Forms

- `OutingForm.max_participants`: whole number, at least 2, and not below the current headcount on edit. Blank clears
  it; a POST that omits it keeps it, like `status` and `circle`.
- `InviteMemberForm`: refuses more people than there are spots.
- `NextMeetupForm`: offers the last capacity, editable, checked against the people ticked.
- `CircleOutingOptionsForm`: the ticked members must fit.

## View guards

- `join_outing`: refuses new requests when full; people with an existing request still get its status.
- `review_join_request`: refuses approval when full and leaves the request pending. Declining still works.
- `invite_member`, approvals and auto-invites check under a row lock, so two at once can't take the last spot.
- Auto-invites skip a full outing and tell its organizer.

## Templates

`_capacity_badge.html` (`4 / 6 going`, plus `Full`) on cards, the detail page and circle rows. Explanations in place of
Request to join, on the request review page (Approve disabled), on the invite page, and in Organizer tools.

## Tests

New `test_capacity.py`: headcount (annotation equals `participants()`), validation, badges, all five paths, reopening,
existing requests, permissions unchanged. Add a full outing to the `test_full_translation` crawl.
