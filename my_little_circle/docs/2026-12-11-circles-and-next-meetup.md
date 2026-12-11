# 2026-12-11: Plan the next meetup and Circles

## Why

Outings were one-offs. Once the date passed, the page went quiet, and the next time the group met someone had to rebuild the invite list from scratch. This change gives friend groups continuity in two phases:

1. **Plan the next meetup** (quick win): roll any outing over into a new one with the same people.
2. **Circles** (long-term hub): a lasting group above outings, with members, a shared bucket list, and outings linked to it.

## What was built

### Phase 1: Plan the next meetup
- **Route.** `GET/POST /<uuid>/plan-next/` → `views.outing_plan_next`, using `NextMeetupForm(source=, user=)` and the service `meetups.plan_next_outing()`.
- **Form.** It asks for a new title, date, optional end date and start time, and whether to "meet at the same place". The member checkboxes default to the source's participants; for a circle outing, the current circle members are also offered, unticked. The source's activities can be carried over, none ticked by default.
- **What carries over.** Description, visibility, voting style, reminder, and the circle (only if the user is still a member). If chosen, the location comes along together with its derived fields (`resolved_location_url`, latitude/longitude, `coordinates_source`).
- **What starts fresh.** Status `planned`, no archive date, no reminder sent, a new `public_id`, and no votes, comments, join requests, banner, or gallery. Carried-over activities are new rows with no votes or comments, and keep the original suggester.
- **Lineage.** New field `Outing.previous_outing` (`SET_NULL`, related name `follow_ups`). The detail page shows "Follows on from …" and "Next meetup: …", but only for outings the viewer can see.
- **Detail page.**
  - Organizers get a "Plan the next meetup" button in Organizer tools; participants get one in their "You're going" card.
  - On past, completed, or archived outings, participants also see a marigold callout (`data-testid="plan-next-callout"`).
- **Notifications.** Invitees get an `INVITED` notification: "X planned the next meetup: Title".

### Phase 2: Circles
- **Models:**
  - `Circle`: name, description, `public_id`, owner, `members` through `CircleMembership`.
  - `CircleMembership`: unique per (circle, user), with `added_by` and `joined_at`.
  - `CircleIdea`: the bucket list, with `done_at`.
  - `Outing.circle` (`SET_NULL`).
  - A new notification kind, `CIRCLE_ADDED`.
- **Routes** (`circle_views.py`, all under `/circles/`):
  - list, `new/`
  - `<uuid>/`, `edit/`, `delete/`
  - `members/add/`, `members/<id>/remove/`
  - `ideas/add/`, `ideas/<id>/toggle/`, `ideas/<id>/delete/`
  - `outings/new/`
- **Circle page:**
  - Coming-up and past meetups, filtered by `visible_to`.
  - The bucket list: add, tick off, put back, remove.
  - The members list, organizer tools (add people, edit, delete in a modal), and "Leave this circle" for everyone else.
- **Planning from a circle.** Uses the normal outing form (default **private**) plus a "Your circle" section: members (all ticked), bucket-list ideas to import as activities, and an option to tick those ideas off.
- **Existing outings.** They can be linked to a circle from the edit form. The field offers only your circles, plus the current one.
- **Navigation.** A "Circles" link in the main nav for signed-in users. Outing pages show a circle chip only to circle members.

### Migration
`0020_circles_and_next_meetup` adds `previous_outing`, `circle`, the three circle models, the membership constraint, and the new notification choice. It's additive only; no data migration was needed. Before migrating, the database was backed up to `db-backup-pre-circles-2026-12-11.sqlite3`.

## Decisions and why

| Decision | Why |
|---|---|
| **Circles and roll-overs pre-fill `invited_members` once; they never grant access** | The whole permission layer (`visible_to`, `plannable_by`, `.ics`, QR, `/map/`, the 404 rules and `test_public_ids`) keeps a single source of truth. Dynamic "circle members can see circle outings" access would have touched every query and made "remove from circle" ambiguous. The cost: someone added to a circle later isn't automatically on outings that already exist (listed under next steps). |
| **Any participant can plan the next meetup, and becomes its owner** | The person who wants to keep the group going is often not the original organizer. Participants already see the "Who's going" list, so copying it reveals nothing new. The original organizer is ticked by default. |
| **Archived and past outings can be rolled over** | Rolling over a finished outing is the main use case, so `archived_redirect` is deliberately not applied here. |
| **No media is copied** | Sharing a banner or gallery file between two outings would break the "delete files on commit" logic and the per-outing `media/outing_images/<id>/` folders. Photos belong to the day they were taken. |
| **Location's derived fields are copied, not re-synced** | Re-syncing could make network calls (short-link resolution, geocoding) during a request. Copying the already-resolved coordinates is instant, offline, and puts the pin on `/map/` immediately. |
| **Approved join-request members become invited members** | On the next outing they're part of the group, so they shouldn't have to ask to join again. |
| **`previous_outing` and `circle` use `SET_NULL`** | Deleting an old outing or a circle must never cascade into the group's other plans. |
| **Lineage links are filtered by `can_view`** | A follow-up planned without you, or a private predecessor you weren't on, must not leak its title or UUID. |
| **Circles are always private and use UUID URLs** | Same reasoning as outings (no enumeration). Non-members get 404, never 403. |
| **`for_member()` uses a subquery, not a join** | A join on `memberships` made `Count("memberships")` count only the viewer's own row. The test suite caught this. |
| **`OutingForm` keeps the current circle when the field is missing from a POST** | Same pattern as `status` and `voting_mode`, so older clients, tests, and users with no circles can't accidentally unlink an outing. |
| **Circle views live in `circle_views.py`, services in `meetups.py`** | `views.py` was already over 1300 lines. The services can be unit-tested directly. Everything stays function-based. |
| **Owners can't leave their own circle** | A circle always has an organizer. They can delete it instead. Ownership transfer is a possible follow-up. |
| **Imported ideas stay on the bucket list unless "tick them off" is chosen** | Some ideas recur (board games); others are one-offs. The choice is made at planning time. |

## Edge cases covered by tests
- A stranger, or a non-participant on a public outing, gets 404 on plan-next; a pending join request isn't enough; anonymous visitors are sent to login. `outing_plan_next` was added to the `OUTING_ROUTES` matrix.
- Plan-next rejects:
  - a past date
  - an end date before the start
  - a blank title
  - members who weren't participants
  - activities from another outing
- The source's votes, comments, and photos stay untouched, and no network call is made when copying the location.
- A circle carries over only while the user is still a member. Inactive users aren't offered as invitees.
- Each follow-up gets its own `.ics` UID, and its 404 rules still hold. Map pins appear only for viewers who can see the outing.
- The `CIRCLE_ROUTES` matrix:
  - a stranger gets 404 everywhere and nothing changes
  - anonymous visitors are sent to login
  - members get 404 on owner-only routes
  - ideas from another circle return 404
- Removing someone from a circle, or deleting the circle, leaves outing invitations and outings in place. Adding someone to a circle doesn't let them open its private outings.
- The `OutingForm` circle field offers only your own circles. A circle that belongs to someone else is rejected. A missing field keeps the current circle and a blank value clears it. The current circle stays valid after its owner leaves.

## Verification
- `manage.py makemigrations --check --dry-run`: No changes detected.
- `manage.py check`: no issues.
- `manage.py test`: **536 tests OK** (466 existing + 70 new: `test_next_meetup.py` 32, `test_circles.py` 38; `outing_plan_next` GET/POST also added to the existing `OUTING_ROUTES` matrix). Every test uses `MediaTestCase` (temporary `MEDIA_ROOT`, network blocked).
- `runserver` smoke test: `/` 200, `/map/` 200, `/accounts/login/` 200, `/circles/` and `/circles/new/` → 302 to login with `next`.

## Next steps
- Owner-confirmed "also invite new circle members to upcoming circle outings".
- Co-organizers for circles and outings; transferring circle ownership.
- A recurring cadence ("every first Sunday") built on plan-next; pulling bucket-list ideas into plan-next.
- A circle activity feed (new ideas, new outings) using the existing `notify()`.
