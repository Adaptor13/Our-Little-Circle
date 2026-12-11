# 2026-12-11: RSVP deadline, and a participant-only outing chat

Follows `2026-12-11-auto-invite-and-email-login.md`. Migration `0022_rsvp_deadline_and_outing_chat` (adds one nullable field and one table, so existing rows are unaffected). The database was backed up to `db-backup-pre-rsvp-chat-2026-12-11.sqlite3` before migrating.

## A. RSVP deadline

### Problem
Public outings took join requests right up to the day itself, so organizers couldn't lock in a headcount.

### Design
- **Schema:** `Outing.rsvp_deadline = DateField("RSVP by", null=True, blank=True)`. It's a **date, not a datetime**, to match `proposed_date`/`end_date` (also `DateField`s) and the existing date validation. It's inclusive: RSVPs stay open through the whole deadline day.
- **Model helpers:**
  - `outing.rsvp_closed` is `rsvp_deadline < date.today()`, the same clock as `is_past`/`upcoming()`.
  - `outing.accepts_join_requests` = public **and** not archived **and** not `rsvp_closed`. Templates use it to decide whether to show "Request to join".
- **Validation:** shared helpers in `forms.py` are used by both `OutingForm` and `NextMeetupForm`.
  - `check_rsvp_deadline()` (field level): a new or changed deadline can't be in the past. As with `proposed_date`, an **unchanged** past deadline is accepted on edit, so a closed outing can still be edited. The browser `min` is left off in that case so the form can still submit.
  - `check_rsvp_before_outing()` (form level): the deadline must be **on or before `proposed_date`** (the first day of a multi-day outing). This also catches moving the outing earlier than a deadline that was kept.
- **Plan the next meetup:** `NextMeetupForm` has its own `rsvp_deadline` field that **starts blank**. The old deadline belonged to the old date, so carrying it over would either be in the past or silently wrong. `plan_next_outing()` saves whatever the user enters.
- **Enforcement (`join_outing`):** once `rsvp_closed`, a POST from someone with **no existing join request** is refused with a warning ("RSVPs for this outing closed on Dec 10, 2026. Ask the organizer…"). No `JoinRequest` and no notification are created. The other cases keep their existing messages: the owner, invitees, and people with a pending, approved or rejected request.
- **Still allowed after the deadline:** the organizer can `invite_member`, and can list and approve or reject pending requests (`join_request_list`, `review_join_request`). The deadline only closes the *self-service* path.
- **UI (`outing_detail.html`):**
  - The facts row gets a 4th fact (`data-testid="rsvp-deadline"`): "RSVP by Sun, Dec 13", or "RSVPs closed Thu, Dec 10".
  - In the sidebar join card, open outings show a "RSVP by …" note under the button (`rsvp-by-note`). Closed ones show an "RSVPs closed" pill with "ask the organizer" copy (`rsvp-closed`) and no form.
  - The mobile action bar uses `accepts_join_requests`.
  - Organizer tools explain that invites and reviews still work (`rsvp-closed-owner`).
  - Signed-out visitors see "RSVPs … closed" with the log-in buttons kept, because they may have been invited.
- **Admin:** `rsvp_deadline` is added to `OutingAdmin.list_display`.

### Why these choices
| Choice | Reason |
|---|---|
| `DateField` over `DateTimeField` | Outings are planned by day (time is optional). A date avoids time-zone edge cases and reuses the existing date validation and widgets. |
| Inclusive deadline day | "RSVP by Friday" means Friday still counts. |
| Deadline ≤ `proposed_date` | An RSVP after the outing has started makes no sense. It's compared with the first day, not `end_date`. |
| Closed only for *new* requests | People already in the queue get an honest status, and organizers can still decide on them. |
| No scheduled job | It's computed on read (`rsvp_closed`), so cron isn't needed on PythonAnywhere and nothing can drift. |

## B. Outing chat (polling, no WebSockets)

### Problem
Activity comments are for planning ideas. Day-of logistics ("running 10 mins late", "parked outside") had nowhere to go.

### Design
- **Schema:** `OutingMessage`:
  - `outing`: FK, CASCADE, `related_name="chat_messages"`.
  - `author`: FK, CASCADE, `outing_messages`.
  - `body`: `TextField(max_length=1000)`.
  - `created_at`: `auto_now_add`.
  - Ordering is `(created_at, id)`, with index `outing_msg_cursor_idx` on `(outing, id)`.
  - Deleting an outing (or a user) deletes their messages. Messages have no media, so no file cleanup is needed.
- **Access:** every chat view looks the outing up with `get_object_or_404(Outing.objects.plannable_by(user), public_id=…)`, which covers the organizer and invited and approved members who can still see the outing.
  - Everyone else gets **404**: strangers, pending or rejected requesters, removed members, approved members of an outing that turned private, and **anonymous users**. Anonymous users get a 404 rather than a login redirect, because a JSON client can't follow one and a redirect would add nothing.
  - The detail page shows the card only when `outing.can_plan(user)` (the same rule), so the card never appears for someone the API would turn away.
- **Endpoints** (`outings/chat_views.py`, services in `outings/chat.py`):

  | Route | Method | Behaviour |
  |---|---|---|
  | `/<uuid>/chat/messages/` (`outing_chat_messages`) | GET | Without `after`: the latest `CHAT_PAGE_SIZE`=50, oldest first, with `has_older`. With `after=<id>`: up to 50 messages with `id > after`; `has_more` means poll again now. A bad cursor (`abc`, `-1`) returns 400. The JSON is `{messages, last_id, has_more, has_older, can_post, poll_seconds}`. |
  | `/<uuid>/chat/send/` (`outing_chat_send`) | POST | `OutingMessageForm` (trimmed, required, ≤1000). Returns JSON 201 `{message}`, 400 `{error}`, or **409** when archived. Without `Accept: application/json` it uses messages plus a redirect to `#chat`. |
  | `/<uuid>/chat/<int:message_id>/delete/` (`outing_chat_delete`) | POST | The author, or the organizer of *this* outing. Anyone else gets 404. Returns JSON `{deleted}` or a redirect. Also works on archived outings. |

  - All JSON responses send `Cache-Control: private, no-store`.
  - Each message in the JSON carries `id, author, author_name, body, created_at` (ISO, site time zone), `is_mine`, `can_delete`, and **`html`**: the same `_chat_message.html` partial the page uses, rendered on the server with autoescaping. The client never builds markup from user text.
- **Cursor:** the integer message pk. Ids only grow, so `id > after` is gap-free and needs no timestamps. It appears only in chat routes that are already scoped by the outing's `public_id` and the participant check, the same rule as `image_id`/`join_request_id`. Outing URLs still never use the outing pk.
- **Client (`app.js` hook 10, on `[data-chat]`):**
  - Polls every `data-poll-seconds` (25 s). It **pauses while `document.hidden`** and catches up at once when the tab is visible again. It polls again immediately when `has_more` is set.
  - It stops with a notice on 403 or 404 (for example, after being removed from the outing).
  - Sending and deleting use `fetch` with the form's own `FormData`, which carries the CSRF token. The forms are marked `data-no-busy` so hook 1 doesn't disable them.
  - After sending, the client appends the returned html and then polls. It **dedupes by `data-message-id`** and advances `last_id` only from polls, so messages that others sent in the meantime are never skipped.
  - Ctrl/Cmd+Enter sends. The log auto-scrolls only if the user was already near the bottom.
  - Without JS, the forms POST and redirect to `#chat`.
- **UI:** the "Outing chat" card sits in the main column under Activity ideas (`data-testid="outing-chat"`). It has:
  - initials avatars, name links, and a `<time>` stamp;
  - own messages tinted lichen;
  - a trash icon for the author or organizer, with a `data-confirm` prompt;
  - an empty state, and a "Showing the latest 50 messages" note;
  - archived outings show the messages read-only (`chat-readonly`).

  The styles are in `app.css` → *Outing chat*, using tokens only.
- **Admin:** `OutingMessageAdmin` (search body, author, outing).

### Why these choices
| Choice | Reason |
|---|---|
| Polling over WebSockets/SSE | PythonAnywhere's WSGI hosting and SQLite have no Channels, Redis or long-lived connections. A 25 s poll of an indexed `id > n` query is cheap, and a hidden tab costs nothing. |
| `plannable_by` (not `participating`) | It's the same rule as comments and votes. Someone who can no longer see the outing can't keep reading its chat. |
| 404 for anonymous users too | It keeps private outings stealthy and gives JSON clients a clean failure. The CSRF check may answer a token-less browser POST with 403 first, which reveals nothing. |
| Server-rendered `html` in the JSON | One template, escaping guaranteed by Django, and avatars and links identical to the page. The raw fields stay available for other clients. |
| No notifications per message | A busy chat would flood the bell and email. Participants already get notified about invites, status changes and reminders. |
| Archived: read-only, deletes allowed | It matches "archived outings are read-only for planning", while authors and organizers can still tidy up. |
| Hard delete, not soft delete | Chat lines are informal. Other open tabs drop the message on their next page load; polling only adds messages. This limitation is accepted to keep the protocol append-only. |

## Tests
- `outings/tests/test_rsvp_deadline.py` (37): model helpers (deadline day still open); `OutingForm` validation for past, after-outing and multi-day deadlines, keeping a past deadline, and moving the date earlier; create and edit views; join POSTs rejected after the deadline with a message, with no request or notification created; existing requests and invitees keep their messages; the organizer can still invite and review; detail display for stranger, owner, participant and anonymous; `NextMeetupForm` and plan-next (blank by default, saved when set, past and after-date errors).
- `outings/tests/test_event_chat.py` (48): ordering and cascades; a 404 matrix (anonymous, strangers, public non-participants, pending and rejected requesters, an approved member after the outing turns private, removed members, unknown UUIDs, a cross-outing message id); 405s; the polling payload, cursor, empty chat, other outings, a bad cursor (400), page caps with `has_more`/`has_older`, escaping, and archived; send (JSON and form fallback, blank, too long, archived 409, no notifications, picked up by another user's poll); delete (author, organizer, other participant 404, archived); the card (participants only, `data-last-id`, delete buttons, read-only, latest page, UUID-only links).
- `test_public_ids.py`: the three chat routes are added to `OUTING_ROUTES` (a stranger gets 404 everywhere and data is untouched), and `ANONYMOUS_404_ROUTES` lists the routes that answer anonymous users with 404 instead of a login redirect.
- Manual browser check (scratch DB, Playwright, 1280 and 390 px):
  - an in-place send was appended without a reload, and `<b>` showed as text;
  - another user's message arrived via polling within one interval, with no duplicate of the user's own message;
  - no horizontal overflow;
  - the RSVP-closed page showed no "Request to join" button and the closed pill.

## Follow-ups
- Show the RSVP deadline on list cards, and send a "RSVPs close tomorrow" nudge with `send_outing_reminders`.
- Chat: an unread count or badge per outing, an "older messages" loader (`before=<id>`), sync deletions to other open tabs (e.g. return the current ids or a tombstone list), and a per-user send rate limit.
