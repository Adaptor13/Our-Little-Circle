# 2026-12-11: Chat bubbles, Circles icon, language switcher, and a header/chat audit

Follows `2026-12-11-circle-invites-rsvp-and-chat-polish.md`. **No migration** (no model changes); the latest is still `0023`. Tests: 753 → 803.

## Scope check: what was already built
The request repeated four chat items. All four shipped in the previous round (migration 0023) and were **verified again, not rebuilt**:

| Item | Where |
|---|---|
| `?before=<id>`, `has_older`, and "Load older messages" with scroll kept | `chat.messages_before()`, hook 10 |
| Deletion sync across tabs | `?oldest=` → `live_ids` / `live_from` |
| Per-user send limit → 429 | `chat.seconds_until_can_send()` (10 per 60 s, DB-counted) |
| Unread tracking | `OutingChatRead`, `annotate_unread_chat()`, card and header pills |

`test_chat_polish` (30 tests) still passes unchanged. In this round's browser check, older messages, unread counts and deletions all still worked with the new bubble markup. The pruning and load-older code works off `data-message-id`, which didn't change.

## C. Messaging-style bubbles
- **Template (`_chat_message.html`).** Every `<li>` still has the same `id`, `data-message-id` and `is-mine` class, so JS, deletion sync and the JSON `html` all work as before.
  - **Others:** avatar, linked name (`.chat-author`), time, and delete (organizer only), then the bubble.
  - **Mine:** no avatar and no profile link. A visually hidden "You" keeps screen readers informed. Time and delete sit right-aligned above the bubble.
- **Alignment is per viewer.** It's decided by `message.author_id == user.id` at render time, so the same message is "mine" for its author and "theirs" for everyone else. That covers the page and each JSON poll response.
- **CSS:**
  - The `border-top` dividers are gone; rows are separated by `margin-top: .75rem`.
  - `.chat-stack` caps a bubble at `min(78%, 34rem)` (86% under 576 px). `is-mine` uses `justify-content: flex-end`.
  - Bubbles use the existing tokens: fog with a border for others, lichen with `#c9dccd` for mine. The corner nearest the speaker is tucked to `.25rem`, the rest at `--olc-radius`.
- **Audit fix (contrast):** chat meta and the delete icon moved from `--olc-subtle` (#7f8d85, about 3.5:1 on white, too low for 13 px text) to `--olc-muted` (#5b6a62, about 5.9:1). Delete turns berry on hover and focus.

## D1. Circles icon
A new `ICONS["circles"]`: two interlocking rings, echoing the brand mark. The Circles nav link uses it instead of `star`, which stays with My outings.

## D2. Internationalisation (English, Bahasa Melayu, 简体中文)
- **Settings:**
  - `LANGUAGE_CODE = "en"` (was `en-us`; same formats and strings).
  - `LANGUAGES` is the three languages from the request.
  - `LOCALE_PATHS = [BASE_DIR / "locale"]`.
  - `LocaleMiddleware` sits after sessions and before `CommonMiddleware`.
  - `path("i18n/", include("django.conf.urls.i18n"))` gives the POST-only `set_language`.
- **How the language is picked:** the `django_language` cookie (set by the switcher), then `Accept-Language` (`zh-CN` → `zh-hans`, `ms-MY` → `ms`), then English. Responses get `Vary: Accept-Language`.
  - **No `/ms/` URL prefixes.** `i18n_patterns` would change every outing URL and share link, and the outing URL rules depend on `public_id` URLs staying put.
- **The switcher (`base.html`, `data-testid="language-switcher"`):**
  - It's in the header for signed-in and signed-out visitors: a ghost pill with the **globe SVG icon** and the current language in its own name, opening a menu that lists each language in its own name and ticks the current one.
  - I used the icon set's globe rather than the 🌐 emoji, following the design-system rule "never use emoji as icons". It reads the same and keeps the stroke weight.
  - It's one POST `<form class="dropdown-menu">` with one submit button per language, so it works without JS.
  - Its `next` comes from `{% language_return_path %}`: the current path and query, with any `next` parameter dropped **unless it's local**. Before that fix, the page echoed `?next=https://evil.example` (caught by `test_share_links`). `set_language` checks `next` again on the server.
- **What's translated:** the header and footer, the account menu, toasts' close label, the login and register pages (including the error summary plural), the password Show/Hide labels, and the chat message controls.
  - Not yet translated: page content, Python messages and form errors, emails, and notifications.
  - Notifications are stored as text when created. The `send_outing_reminders` cron runs in English, so notifications would need per-recipient language before translating them makes sense.
  - Dates already follow the language through Django's locale formats ("Dis 11", "12月11日"). Decimal separators are `.` in all three, so map coordinates and `data-*` numbers are safe.
- **Catalogs without GNU gettext:**
  - Neither this machine nor PythonAnywhere has `msgfmt` or `xgettext`, so `makemessages` and `compilemessages` can't run.
  - `locale/{ms,zh_Hans}/LC_MESSAGES/django.po` are edited by hand (UTF-8, `nplurals=1`).
  - `manage.py compile_translations` (pure Python, about 150 lines) compiles them to `.mo`: comments, fuzzy entries (skipped), `msgctxt`, plurals, multi-line strings and escapes. Untranslated entries are left out, so they fall back to English. The output is byte-for-byte deterministic.
  - `--check` exits 1 when a committed `.mo` is out of date.
  - Both `.po` and `.mo` are committed, so deploys need no build step.
- **Guard rails (`test_i18n`):**
  - Every template msgid (translate tags, `_()` literals, `blocktranslate` bodies including plurals) must exist **translated** in both catalogs.
  - Placeholders like `%(name)s` must survive translation.
  - The `.mo` files must be current.
  - JS-embedded labels go through `escapejs`.
  - **Adding a translatable string:** add it to both `.po` files, then run `compile_translations`.

## E. Audit loop (review, fix, re-check)
I reviewed the diff, then measured the header and chat in a browser (scratch DB, Playwright) at 320–1400 px in all three languages, signed in and out. Every fix was re-measured before moving on.

| # | Found | Fix |
|---|---|---|
| 1 | Language menu rendered **no options**: `LANGUAGES` isn't in template context without the i18n context processor | `{% get_available_languages as LANGUAGES %}` before `get_language_info_list` (test: every option listed) |
| 2 | Switcher's hidden `next` echoed an external `?next=` into the page | `language_return_path` tag (above) |
| 3 | **768–991 px: header overflowed by up to 237 px**, and the brand wrapped onto 3 lines. This was already there for signed-in users; the longer Malay labels made it worse | Collapse at `lg` instead of `md`; `white-space: nowrap` on brand, links and tool buttons; the account name shows from `xl`; links get tighter side padding from 992 to 1399 px |
| 4 | Signed-out phones (320–390 px) wrapped the header to 2 rows. This was already there (it needed about 361 of 351 px before the globe) | Below 576 px, Log in moves into the hamburger menu; below 380 px, Sign up does too; the language name shows only from 768 px (signed out) or 1200 px (signed in) |
| 5 | 13 px chat meta at about 3.5:1 contrast | `--olc-muted` (above) |
| 6 | Translations inside a `<script>` were only HTML-escaped | `{% translate … as x %}` + `{{ x|escapejs }}` |

**Result:** the header is one row (58/59 px) with `scrollWidth − clientWidth = 0` at 320, 360, 379, 380, 390, 575, 576, 700, 767, 768, 991, 992, 1100, 1199, 1200, 1280, 1300, 1399 and 1400 px, in en, ms and zh-hans, signed in and out. In the chat at 1280 px, my bubbles sit flush right (15 px gutter for the scrollbar) and others sit left after the avatar. At 390 px it's the same, with no overflow.

**Checked and fine:**
- `set_language` is CSRF-protected and POST-only (a GET never sets the cookie), and refuses unknown codes and external `next` URLs.
- The chat JSON keeps `Cache-Control: private, no-store`, and the 404 rules are unchanged (`test_public_ids`).
- `blocktranslate` variables are autoescaped.
- Hiding the profile link on your own messages exposes nothing new.

## Tests
| File | Tests | Covers |
|---|---|---|
| `test_chat_bubbles.py` (new) | 15 | mine/theirs classes per viewer (page and JSON), avatar and name only for others, hidden "You", approved members, escaping, delete rights, translated controls (page and JSON), CSS contract (no `border-top`, right alignment, lichen, width cap) |
| `test_i18n.py` (new) | 35 | settings and middleware order, the switcher signed in and out, options and current marker, cookie switching, zh-hans and ms end to end, unknown codes, GET, external `next`, return path, Accept-Language (ms, zh-CN, fr fallback, cookie wins, `Vary`), translated register plural, toggle labels and `escapejs`, login in ms, English default, Circles icon, catalog coverage and placeholders, `.mo` current, the compiler round trip through Python's `gettext` (plural, context, escapes, fuzzy, empty), syntax errors, `--check` on a stale file, header layout contract |

## Follow-ups
- Translate the rest of the UI (outing pages, form errors, `messages`), then store each user's language preference so notifications and emails can be written in it.
- Group consecutive messages from the same author (hide the repeated avatar and name within a few minutes).
- If GNU gettext becomes available, `makemessages` can produce the catalogs; `compile_translations` stays as the deploy-safe compiler.
