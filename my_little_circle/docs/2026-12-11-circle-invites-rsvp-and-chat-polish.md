# 2026-12-11: Circle invitations, RSVP follow-ups, and outing chat polish

Follows `2026-12-11-rsvp-deadline-and-event-chat.md`. Migration `0023_circle_invites_rsvp_reminder_chat_reads`. It adds two tables, one nullable field and one index, and updates the notification choices. No data changes. The database was backed up to `db-backup-pre-circle-invites-2026-12-11.sqlite3` before migrating.

## A. Circle invitations (consent before membership)

### Problem
`circle_add_members` force-added people: they appeared in a circle, and on its auto-invite outings, without agreeing to either.

### Design
- **Schema:** `CircleInvitation`:
  - `circle`: FK, CASCADE, `invitations`.
  - `user`: FK, CASCADE, `circle_invitations`.
  - `invited_by`: SET_NULL.
  - `status`: `pending` / `accepted` / `declined` / `cancelled`.
  - `invited_at`: default now. It's *not* `auto_now_add`, so a re-invite can reset it.
  - `responded_at`.
  - `UniqueConstraint(circle, user)`: one row per pair, like `JoinRequest`.
  - Manager: `.pending()`.
- **Why a separate model, not a status on `CircleMembership`:** `CircleMembership` keeps meaning *active member*. So `Circle.objects.for_member()`, `is_member()`, `member_list()`, member counts, `NextMeetupForm` and the circle outing options all stay unchanged, and none of them can let a pending invitee in by mistake. A pending invitee still gets **404** on every circle route.
- **Flow:**

  | Step | Who | Route | Effect |
  |---|---|---|---|
  | Invite | owner | `circle_add_members` (GET/POST, form unchanged in shape) | `meetups.invite_to_circle()`: `update_or_create` to pending, plus a `CIRCLE_INVITED` notification linking to `/circles/#invites` (the invitee can't open the circle yet) |
  | Accept | invitee | `POST circles/<uuid>/invitation/accept/` | `accept_circle_invitation()` (atomic): create the membership (`added_by` = inviter), mark accepted, **then** `auto_invite_new_circle_members(actor=inviter)`, then `CIRCLE_JOINED` to the owner |
  | Decline | invitee | `POST circles/<uuid>/invitation/decline/` | marked declined; **no notification** (a quiet no) |
  | Cancel | owner | `POST circles/<uuid>/invitations/<user_id>/cancel/` (`safe_next`) | marked cancelled |

  Accept and decline look the invitation up as `pending().get(circle__public_id=…, user=request.user)`, so anyone else, or a second attempt, gets 404. Cancel uses `owned_circle()`, so non-owners get 404. All three are `@login_required` + `@require_POST`.
- **Duplicates and re-inviting:** `CircleMemberForm` rejects current members ("already in this circle") and pending invitees ("already has an invitation waiting"), and leaves both out of the friend checkboxes. Anyone who declined, was cancelled, or **left or was removed** (their row says *accepted* but they have no membership) can be invited again. The same row goes back to pending, with a fresh notification.
- **Auto-invite timing:** auto-invites to the circle's upcoming outings now run **on accept, not on invite**, so nobody lands on outings for a circle they never joined. The inviter stays the `actor`: that keeps the "invited by" wording, and it matters because `notify()` skips the actor, so making the accepter the actor would silence their own outing invitations.
- **UI:**
  - `/circles/` gets an **Invitations** panel (`#invites`, `data-testid="circle-invitations"`). It shows the circle's name, description, member count and who invited you, with **Accept** (primary) and **Decline** (ghost).
  - The owner's circle page lists "Invited" people with a cancel control (`circle-pending-invites`), and so does the invite page (`pending-invites`). Other members don't see pending invitees.
  - Copy changed from "Add" to "Invite" ("Invite people", "Send invitations").
- **Legacy:** members added before this change keep their membership, with no invitation row. `CIRCLE_ADDED` stays as a notification kind for old rows. New kinds: `CIRCLE_INVITED` and `CIRCLE_JOINED` (users icon).

## B. RSVP deadline follow-ups

- **List badges (`_rsvp_badge.html`):** used on `outing_list` cards (new `.card-badges` row under the title) and on the circle page's "Coming up" rows.
  - "RSVP by Dec 16" (`data-rsvp="open"`).
  - "RSVP by today/tomorrow" in marigold (`soon`, using `Outing.rsvp_closes_soon` and the new `rsvp_days_left`).
  - "RSVPs closed" (`closed`).
  - Hidden for past or archived outings.
- **Gap fixed from last round:** the list card's "Request to join" footer, and its signed-out "ask to join" prompt, now use `outing.accepts_join_requests`. Before, cards still showed the button after the deadline, although the POST was refused.
- **"RSVPs close tomorrow" notice:** `send_outing_reminders` also runs `send_rsvp_closing()`.
  - **Which outings:** public, active, not completed, `rsvp_deadline == tomorrow`, and `rsvp_reminder_sent_at` still null.
  - **The organizer** gets "…close tomorrow (Sat 12 Dec). N join requests waiting for you."
  - **Other participants** get "…Share the link if anyone else wants to come."
  - Kind `RSVP_CLOSING` (clock icon). Email follows the usual `notify()` opt-in rules.
  - It's sent once per deadline: `Outing.rsvp_reminder_sent_at` is set in the same transaction, and `OutingForm.save()` clears it when `rsvp_deadline` changes.
  - `--dry-run` lists without sending. The summary line now also reports "RSVP notices sent: N".
  - **Why not pending requesters:** the decision is the organizer's, and pending requesters have already asked. Strangers have no relationship to notify.
  - **Why only "tomorrow":** the command runs every 5–15 min, so a missed day isn't caught up. A "closes today" notice after the fact would be noise.

## C. Outing chat polish

- **Older messages (`before=<id>`):** `chat.messages_before()` returns the page of up to 50 messages just older than `before`, oldest first, with `has_older`.
  - Using `after` and `before` together is a 400. Bad or negative cursors are also 400s, now naming the parameter.
  - Responses also carry `first_id`.
  - The page renders "Showing the latest 50 messages" (the no-JS text) with a hidden **Load older messages** button. JS shows the button, prepends the server-rendered items, and keeps the reader's position: `scrollTop += newHeight - oldHeight`.
  - At the start, the row turns into "This is the start of the chat." Its `min-height` keeps it the same height, so nothing jumps.
  - A `before` fetch never moves the read cursor.
- **Deletion sync:** the client polls `?after=<last>&oldest=<first shown id>`. With `oldest`, the reply adds:
  - `live_ids`: every existing id ≥ `oldest`, ascending, capped at the newest `LIVE_IDS_LIMIT`=1000;
  - `live_from`: where the list starts (higher than `oldest` if capped).

  The client removes shown messages whose id is in `[live_from, last_id]` but not in `live_ids`. The upper bound `last_id` protects the user's own just-sent messages, which can be newer than a poll that was already in flight.
  - **Why ids, not tombstones:** no extra table or soft-delete state, deletes stay hard deletes, and the payload is a list of ints that's usually ≤ 50.
- **Rate limit:** `chat.seconds_until_can_send(user)` allows `RATE_LIMIT_MESSAGES`=10 per `RATE_LIMIT_WINDOW_SECONDS`=60, **per user across all outings**.
  - It counts the user's own recent `OutingMessage` rows. That's a DB query on the new `(author, created_at)` index, so it works with no cache backend, across processes, on SQLite and on PythonAnywhere. Django's default LocMemCache is per-process and would undercount.
  - Over the limit, JSON gets **429** `{error, retry_after}` plus a `Retry-After` header, still with `Cache-Control: private, no-store`. The plain-form fallback gets the same message as a toast with a redirect to `#chat`; a bare 429 page would be a dead end without JS.
  - The JS shows the error and keeps the typed text.
  - Concurrent requests could slip one message past the limit. That's acceptable for a courtesy limit.
- **Unread tracking:** `OutingChatRead`:
  - `outing`: FK, CASCADE, `chat_reads`.
  - `user`: FK, CASCADE.
  - `last_read_id`: a PositiveBigInteger cursor.
  - `updated_at`.
  - Unique per (outing, user).

  How it moves and how it's counted:
  - `mark_chat_read()` only moves **forward**, and writes **only when it moves**: one conditional `UPDATE`, else `get_or_create`. Idle polls never write, which matters for SQLite with several tabs polling every 25 s.
  - It moves when the participant opens the outing page (`chat_context` counts unread *first*, then marks) and when an `after` poll or the latest page returns newer messages. A poll comes from a visible tab, because polling pauses while `document.hidden`.
  - "Unread" = messages from **others** with `id > last_read_id`. The user's own messages never count.
  - `chat.annotate_unread_chat(qs, user)` adds `unread_chat_count` in one query (correlated `Subquery` + `Coalesce`). It's wrapped in `Case(When(participant))`, so non-participants and anonymous users always see 0: a card never hints at a chat they can't open. On querysets already limited by `visible_to`, that's the same rule as `plannable_by`.
  - It's applied in `get_visible_outings()` (list cards, `_unread_chat_badge.html`: "2 new messages") and on circle "Coming up" rows.
  - The chat header shows "N new since your last visit" (`data-testid="chat-unread"`) once per visit.

## Tests

| File | Tests | Covers |
|---|---|---|
| `test_circle_invitations.py` (new) | 34 | invite creates pending + notification; no member or outing access while pending; duplicates; friends filtering; accept (membership, owner notice, auto-invites with the inviter as actor, 404 for others and on a repeat); decline (quiet); cancel (owner only, `safe_next`); cascade; re-invite after decline, cancel and leaving; legacy members; the `/circles/` panel; owner-only pending list; notification rendering. Its `login()` drops the messages cookie: Django's cookie message storage otherwise carries one user's toast to the next account on the same test client. |
| `test_chat_polish.py` (new) | 30 | `before` paging through 3 pages, edges, 400s; the load-older control; `live_ids` (only on request, deletions, deleted oldest, cap, other outings); rate limit (429 + `Retry-After`, form fallback, across outings, window expiry, per user); unread (page count once, forward-only cursor, no write on idle poll, list badge, no badge for non-participants or anonymous users, owner and approved counts, circle rows, cascade) |
| `test_rsvp_followups.py` (new) | 16 | `rsvp_days_left` / `rsvp_closes_soon`; open, soon, closed and hidden badges; the card "Request to join" respecting the deadline; circle rows; the reminder (recipients, pending count, once only, dry run, filters, re-arming on a deadline change, email opt-in, notification page) |
| `test_auto_invite.py` | 28 | `add_to_circle()` now invites and then accepts as each person; the trigger test expects `CIRCLE_INVITED` + `CIRCLE_JOINED`; a new test checks that nothing happens before accepting |
| `test_circles.py` | — | the add test now asserts invitations instead of memberships; the three new routes are added to `CIRCLE_ROUTES` (cancel in `OWNER_ONLY`) |

Manual browser check (scratch DB, Playwright):
- the invitations panel, and accept → circle page;
- load older: 50 → 59 messages, then the start-of-chat line with the position kept;
- a server-side delete disappeared from an open tab on the next poll;
- 429 showed "You're sending messages quickly…" with the text kept;
- the 390 px card showed "RSVP by tomorrow" and "1 new message" with no overflow.

## Follow-ups
- An invitation expiry, a "resend" with a cooldown, and a navbar count of pending circle invitations.
- An unread chat count in the navbar or the notification bell.
- A cache-backed rate limiter when moving off a single worker with a shared cache (Redis/Memcached). The DB counter stays correct until then.
- A "closes today" catch-up notice if cron reliability becomes an issue.
