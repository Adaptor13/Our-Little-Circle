# 2026-12-11: Auto-include new circle members, and login by username or email

Follows `2026-12-11-circles-and-next-meetup.md`. Migration `0021_outing_auto_invite_and_exclusions`. The database was backed up to `db-backup-pre-auto-invite-2026-12-11.sqlite3` before migrating.

## A. Auto-include new circle members

### Problem
Circle outings copied their invite list once, at creation. Anyone who joined the circle afterwards missed outings already on the calendar, unless the organizer re-invited them by hand.

### Design
- **Schema (on `Outing`):**
  - `auto_invite_circle_members`: a BooleanField, default `False`.
  - `excluded_members`: an M2M to users, related name `excluded_outings`. It lists the people the organizer removed from that outing by hand.
- **Defaults:**
  - Planning from a circle (`CircleOutingOptionsForm.auto_invite`) starts with the box ticked, so the organizer unticks it for a smaller sub-group.
  - In `OutingForm`, the checkbox is ticked by default on create, but `clean()` forces it off when no circle is linked. Standalone outings therefore always save `False`.
  - Plan-next copies the setting only when the circle carries over.
- **Unticked vs. not shown:** an unticked checkbox sends nothing in the POST. To tell that apart from a page that didn't show the checkbox at all, the template posts a hidden `auto_invite_field_shown` marker next to it. Without the marker, `OutingForm` keeps the current value, the same "omitted means unchanged" rule already used for `status`, `voting_mode` and `circle`.
- **Trigger:** `circle_add_members` calls `meetups.auto_invite_new_circle_members(circle, people, actor=…)` inside the same transaction that creates the memberships. It applies to outings linked to the circle that meet all of these conditions:
  - auto-invite is on;
  - not archived (`.active()`);
  - still upcoming, by end date if set, else start date (`.upcoming()`);
  - status is not `completed`;
  - the organizer is still a circle member.

  For each such outing, the newcomer is skipped if they are the organizer, already invited, or in `excluded_members`. Otherwise they are added to `invited_members`, any pending join request they have is approved (just like `invite_member`), and they get an `INVITED` notification. The success message tells the organizer how many outings the newcomers were added to.
- **Manual removal sticks:** `remove_member` now also adds the person to `excluded_members`. Two actions undo that: inviting them directly (`invite_member`), or approving their join request (`review_join_request`). Exclusions are per outing.
- **Leaving or being removed from a circle** changes nothing on outings. The person keeps any invitations they already have, and it doesn't count as a manual removal. This matches the existing rule that circle membership never grants or revokes outing access.

### Why these choices
| Choice | Reason |
|---|---|
| Write to `invited_members` instead of granting access dynamically | `visible_to`/`plannable_by`, `.ics`, the QR code, `/map/` and the 404 rules stay unchanged and keep one source of truth. Auto-invited people are ordinary invitees, so the organizer can remove them like anyone else. |
| Only active, upcoming, not-completed outings | Inviting someone to an outing that's already over is noise, and archived outings are read-only. |
| Organizer must still be a circle member | Someone who left the group shouldn't keep pulling its new members into their outings. |
| `excluded_members` instead of checking notification or join-request history | An explicit record, owned by the organizer's action, is simple to test and lets a direct invitation undo it. |
| Off by default on the model | Existing outings (and standalone ones) don't change behaviour after the migration. Only outings that opt in, through the circle flow or the checkbox, take part. |
| Not applied retroactively when linking an existing outing to a circle | The setting is about people who join *later*. Inviting the whole circle in bulk when linking would surprise organizers. They can use "Invite people". |

## B. Login with username or email

### Design
- **`outings/auth_backends.py`:** `UsernameOrEmailBackend(ModelBackend)` with a helper `find_login_user(login)`.
  1. The input is trimmed, and an exact username match via `get_by_natural_key` always wins. Django usernames are case-sensitive, and a username that happens to look like an email still logs in.
  2. Otherwise, if the input contains `@`, it looks for accounts with that email, ignoring case and skipping blank emails. **Exactly one** must match. If two accounts share the address (possible for accounts created before emails had to be unique), the login is refused with the normal generic error rather than guessing or raising `MultipleObjectsReturned`. Those users can still log in with their username.
  3. `check_password` plus `user_can_authenticate`, so inactive users are refused.
  4. When no account matches, a dummy `set_password` runs anyway. This is Django's timing-attack defence, so response time doesn't reveal whether an account exists.
- **Settings:** `AUTHENTICATION_BACKENDS = [UsernameOrEmailBackend, ModelBackend]`. Django logs out a session whose stored backend isn't in this list, so keeping `ModelBackend` second means nobody already logged in gets signed out by this deploy. The cost is one extra password hash on a *failed* login, which is acceptable.
  - With two backends, `login()` must be told which one to use. `register` now passes `backend=LOGIN_BACKEND`. The test suite caught this: 7 existing tests failed until it was fixed.
- **Form:** `CircleAuthenticationForm` (label "Username or email", `maxlength` 254 because emails can be longer than the 150-character username limit, generic `invalid_login` copy). `CircleLoginView.authentication_form` uses it.
  - `login.html` shows the new label, help text, `maxlength` and error copy. `?next=`, the session return fallback, and "Forgot your password?" are unchanged.
- **Duplicates:** registration and profile edit already reject an email another account uses, ignoring case (`clean_account_email`). The backend's refusal covers legacy data only.
- **Admin:** `/admin/login/` calls the same `authenticate()`, so staff can use their email too. `AdminAuthenticationForm` still rejects non-staff accounts.
- **Password reset:** unchanged. It already works by email, and the reset email still includes the username.

## Tests (51 new; 587 total)
- **`test_auto_invite.py`** (27):
  - New member invited and notified; the success message reports the count.
  - The new invitee gets the detail page, the `.ics` and the map pin.
  - Opted-out outings: the new member gets a 404 on the outing.
  - Past, completed and archived outings are skipped; a multi-day outing already in progress is still included.
  - Other circles and standalone outings are untouched.
  - Outings organized by a member are included; outings whose organizer left the circle are skipped.
  - Already-invited people and owners get no duplicate invitation or notification.
  - A pending join request is approved; several people can be added at once.
  - Manual removal sticks across leaving and rejoining the circle; a direct invite or an approved join request lifts it; exclusions are per outing; a removed member gets 404 on the page and the `.ics`.
  - Leaving the circle, or being removed from it, keeps outing access; re-adding someone doesn't duplicate anything.
  - The form defaults, the hidden-marker behaviour, no circle means off, the detail-page note, and plan-next carrying the setting over.
- **`test_email_login.py`** (24):
  - Username login unchanged; email login works with any capitalisation and surrounding spaces; wrong password refused; usernames stay case-sensitive.
  - Inactive accounts refused; duplicate emails refused while usernames still work; blank and `@`-only input refused.
  - A username that looks like an email takes priority; missing credentials return no user; the timing hash runs for unknown logins.
  - The login page copy and `maxlength`.
  - Redirects: the safe `next`, an external `next` ignored, the session return after opening a shared link.
  - The generic error message; long emails; existing `ModelBackend` sessions stay valid; registration logs in through the new backend.
  - Admin login by email works for staff and is refused for non-staff; email login works after a password change; registration still blocks duplicate emails.

## Verification
- `manage.py makemigrations --check --dry-run`: No changes detected.
- `manage.py check`: System check identified no issues (0 silenced).
- `manage.py test`: **Ran 587 tests, OK** (536 before this change, plus 51 new). Tests use `MediaTestCase`: a temporary `MEDIA_ROOT` and no network access.

## Follow-ups
- A one-off report or management command listing legacy duplicate emails, so those accounts can be cleaned up.
- Rate-limiting login attempts. This matters more now that both an email and a username can be tried for each account.
- Offering to invite the current circle members when an existing outing is first linked to a circle (with the organizer's confirmation).
