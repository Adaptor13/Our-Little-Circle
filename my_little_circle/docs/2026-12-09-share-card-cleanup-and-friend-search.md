# 2026-12-09: A leaner share card, and case-insensitive friend search

## Goals

1. The **Share this outing** card had grown to eight controls: the link field, Copy link, Share…, Email, Text message, WhatsApp, Telegram and the QR panel. The OS share sheet behind **Share…** already lists Mail, Messages, WhatsApp and the rest, so the per-app buttons were redundant clutter.
2. The Friends page had no real search, only an "add by exact username" box. Members typing "adapter" expected to find "ADAPTER" and partial names. The exact lookup could also **crash with a 500**: Django usernames are case-sensitive, so "ADAPTER" and "adapter" can both exist, and `get(username__iexact=…)` then raised `MultipleObjectsReturned`.

## What changed: share card (`_share_link.html`, `app.js` hooks 7–8, `sharing.py`)

- The card now has three controls:
  1. **Copy link**: unchanged, including "Copied!" and the `role=status` message.
  2. **One share action**:
     - **Share…** where the browser has a share sheet.
     - **Email link** otherwise. That covers desktop browsers without Web Share and visitors without JS.
  3. **QR code**: unchanged, with Download PNG / SVG and its load-failure fallback.
- **Removed:** the Text message, WhatsApp and Telegram buttons, and `sharing.share_targets()`. The detail view now passes `share_email_href` (from `sharing.email_share_href()`) instead of `share_targets`.
- **Hook 8 behaviour:**
  - The button is rendered `hidden`. JS shows it only if `navigator.share` exists and `canShare()` accepts the data, and in that case it hides `[data-share-fallback]`.
  - **Cancel** (`AbortError`): silent, with no message.
  - **Any other failure** (`NotAllowedError`, `TypeError`, a share sheet that went away): the link is **copied instead**, and the status line says "Couldn't open your device's share sheet. The link was copied instead, so you can paste it anywhere." If copying fails too, the field is selected and the message asks the member to copy it.
  - It also re-checks support at click time ("Sharing isn't available in this browser…").
- Hooks 7 and 8 now share `copyText()` (Clipboard API → `execCommand` on the field) and `announce()` (a status message that clears itself), so both fall back the same way.
- Why keep email as the one fallback rather than nothing: on a desktop browser without a share sheet, Copy link plus the QR code already cover most cases. "Send this in an email" is the only common route left that needs no app, and a `mailto:` works without JS.

## What changed: friend search (`/friends/?q=`)

- A **Find friends** search box sits at the top of the Friends page. It uses GET, so results can be bookmarked and the Back button works.
- **Matching** is in `outings/models.py`:
  - `search_terms()` splits on whitespace, drops a leading `@`, and allows up to 5 words.
  - `member_search_filter()` requires **every word** to appear, ignoring case (`icontains`), in the **username, profile display name, first name or last name**. "ada love" finds Ada Lovelace (@ADAPTER).
  - **Email is never searched**, because addresses are private.
- **Where results go:**
  - **Your friends** (left) is filtered by the query, with "Showing friends matching …" and an empty state.
  - **Other people** (right): `search_members()` returns active members other than you.
    - It needs at least 2 characters, so one letter can't list everyone, and returns at most 20 results.
    - Results are ranked: exact username first, then the same name in other capitals, then usernames starting with the first word, then the rest alphabetically.
    - Friends aren't repeated here.
- **Friend status rules are respected** for each result:
  - *Add friend* when there's no relationship.
  - *Request sent* (a pill, no button) when you've asked them.
  - *Accept request* when they've asked you. This uses the existing "sending back a request accepts it" rule.
  - Buttons post to the existing `friend_request_send` with `next` set to the search URL, so you land back on your results. No new mutation endpoint was added.
  - Search shows only what any signed-in member already sees on a profile page: display name, username and avatar.
- **Add by username** (`FriendRequestForm`), still used by profile pages and the result buttons:
  - It tries the exact username first, then a **unique** case-insensitive match among active users.
  - If several accounts differ only in capitals, it asks the member to pick from the search results instead of crashing.
  - A leading `@` is ignored, and inactive accounts are "not found".
- The old "Add a friend by username" card was replaced by the search, which finds exact usernames too.

## Known limitation

- On SQLite, `icontains` (`LIKE`) folds case for **ASCII only**, so "émile" won't match "ÉMILE". PostgreSQL and MySQL fold Unicode. Usernames and most names here are ASCII. If that changes, register a `casefold`-based SQLite function or move to Postgres.

## Tests

- New `outings/tests/test_friend_search.py` (20 tests):
  - Lower, mixed and upper case all match "ADAPTER".
  - Partial matches on username, display name, first and last name.
  - Every word must match.
  - `@` and extra spaces are ignored.
  - The viewer, inactive users and email addresses are excluded.
  - The 2-character minimum and anonymous viewers.
  - Ranking.
  - The view's filtered friends list and the result states (none, sent, received).
  - The no-match message, with the query escaped.
  - Add and accept from results returns to the search.
  - Login is required.
  - Add by username: any capitals, the exact match winning, the ambiguous case giving a friendly error and not a 500, and unknown, inactive or self.
- `outings/tests/test_sharing.py` (now 26 tests):
  - Email fallback encoding.
  - The card has copy, a hidden Share… with `data-copy-source`, exactly one fallback link, and the QR plus downloads.
  - A new test checks that the WhatsApp, Telegram and SMS buttons, `target=_blank` links and `share_targets` are gone.
- Full suite: **393 tests pass**. `makemigrations --check` is clean, and there are no model field changes.
- Manual check in Chromium (Playwright) on a scratch database:
  - Share card:
    - A share sheet that rejects with `NotAllowedError` led to the link being copied and the message shown.
    - Cancelling (`AbortError`) left no message.
    - With no `navigator.share`, Share… stayed hidden and Email link was visible.
    - "Copied!" and the QR still work.
  - Friends:
    - "adapter" finds @ADAPTER, and "ADA" returns three people with the right actions, in order.
    - **Add friend** returns to `?q=ADA` and shows "Request sent".
  - There was no horizontal overflow at 1280 or 390 px, and no page errors.
