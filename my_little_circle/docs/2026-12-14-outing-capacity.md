# Optional outing capacity (2026-12-14)

Plan: `2026-12-14-outing-capacity-plan.md`.

## What was built

- **Capacity (optional)** on the create and edit forms, in "Who & how". It includes the organizer; blank means no limit. It must be a whole number, at least 2, and not below the number of people already going.
- **`4 / 6 going`** on cards, the outing page and circle pages when there is a limit, plus a **Full** badge once every spot is taken.
- **A full outing takes nobody else:**

| Path | When full |
|---|---|
| Request to join | Button replaced by an explanation; a direct POST gets a message and creates nothing |
| Approve a request | Button disabled with the reason; a direct POST is refused and the request stays pending. Declining still works |
| Invite | The page explains and links to the fix instead of showing the form; a POST is refused |
| Circle auto-invite | The newcomer is skipped and the outing's organizer gets a notification |
| Plan the next meetup, plan from a circle | Not created until the people ticked fit the capacity |

- Removing someone, or raising or clearing the capacity, reopens the outing straight away.
- Everything is in English, Malay and Simplified Chinese.

## Decisions

**Full is worked out, never stored.** `is_full` is `confirmed_count >= max_participants`. There is nothing to keep in step when people leave or the limit changes, so spots can't get stuck closed.

**One definition of "going".** `OutingQuerySet.with_headcount()` counts the organizer plus everyone invited or approved, once each. These are the same people as `participants()`, and a test compares the two. Pending and declined requests don't count. Lists use the annotation, so more cards don't mean more queries. Anything about to change membership counts again on a fresh row.

**All five ways in are covered, not just the three in the brief.** Auto-invites, next meetups and circle planning would otherwise have walked past the limit. Circle planning ticks everybody by default, so it is the easiest way to exceed one.

**Auto-invites skip and tell the organizer.** Joining a circle shouldn't fail because one of its outings is full, but "new members are invited automatically" shouldn't break silently either.

**Invitations are all or nothing.** Picking 3 people for 2 spots saves nobody and says so. Choosing who misses out is the organizer's decision.

**Invited people hold a spot from the moment they're invited.** The app has no "accept" step for outings: invited people are shown as Going everywhere, and capacity follows that.

**Approvals, invitations and auto-invites count under a row lock**, so two at once can't both take the last spot. SQLite ignores the lock but allows only one writer at a time.

**Existing requests keep their own messages.** Someone whose request is pending or declined sees that, not "full". Pending people are told that approval needs a free spot.

**Plan the next meetup offers the same capacity again**, editable, since bookings tend to repeat. Votes, deadline and photos still start fresh.

**Leaving the field out of a POST keeps the limit; sending it blank clears it**, as with circle and status.

**Full shows on past and private outings too.** It states a fact about the headcount, not only about joining.

## Migration

`0027_outing_capacity` adds one nullable column. Existing outings have no limit. The dev database was backed up to `db-backup-pre-capacity-2026-12-14.sqlite3` (git-ignored) and migrated. Run `migrate` when deploying.

## Verification

- Full suite: 975 tests pass (run together with the ended-outings work). `test_capacity.py` is new, and a full outing was added to the `test_full_translation` crawl.
- Browser, on a scratch database: list, outing, edit, invite, requests, next meetup and circle pages at 320, 390, 768 and 1280 px in three languages, with no sideways scrolling or script errors. Removing someone gave 3 / 4, approving a request filled it to 4 / 4, and lowering the capacity to 2 was refused.

## Known limits

- No waiting list: people aren't told when a spot opens.
- Django admin can exceed the limit on purpose. The outing then shows, say, 5 / 4 and Full, and its edit form asks for a capacity that fits.
- Lowering the capacity in the same instant as an approval could leave an outing one over. It shows as Full and nobody is removed.
