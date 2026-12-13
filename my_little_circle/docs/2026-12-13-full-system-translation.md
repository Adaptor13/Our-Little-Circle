# Full-system translation (decision log, 2026-12-13)

Plan and audit: `2026-12-13-full-system-translation-plan.md`. Earlier work: `2026-12-11-chat-polish-and-i18n.md`.

## What was implemented

The whole app is now available in English, Bahasa Melayu and 简体中文. Before, 51 strings were covered (header, footer, log in, sign up). Now there are 770 in each catalog, with none missing.

- **Pages:** every template, including 404, 500, the map, circles, chat, the share card, password reset pages and its email.
- **Python:** model choices and labels, form labels, placeholders and errors, flash messages, chat JSON errors, `.ics` text, share text.
- **JavaScript:** copy/share messages, chat, FilePond, geolocation, map popups and zoom buttons.
- **Notifications and emails:** shown in the language of the person reading them.
- **Dates and times:** each language has its own order, e.g. `Sat, Mar 8, 2031`, `Sab, 8 Mac 2031`, `2031年3月8日 星期六`.
- **The choice persists:** one-year cookie, plus `Profile.language` for signed-in members.

## Choices and why

| Choice | Why |
|---|---|
| Keep Django's `.po` files, one per language, English as the key | Already in place. English pages need no catalog, and the existing tests kept passing unchanged. |
| New `update_translations` command | GNU gettext isn't installed, so `makemessages` can't run. It uses Django's `templatize` and Python's `ast`, and refuses an f-string inside `_()`, which could never match a catalog entry. |
| Whole sentences with named placeholders, never joined fragments | Word order differs between the three languages. |
| Notifications store a msgid and parameters (`message_data`) | The reader isn't the person who triggered the event. `message` still holds the English text for the admin and as a fallback. |
| `Profile.language` beside the cookie | Emails and reminders have no browser. At login an existing cookie wins, so a choice made on this device is never overwritten; a new device takes the profile's language. |
| JS strings in one JSON block (`js_strings.py`, `olcText()`) | Same catalogs as everything else. Django's `JavaScriptCatalog` would add a second domain and an extra request. |
| Date formats are translatable strings | Django's own Malay and Chinese formats gave odd results, e.g. "MALAM" (night) for every PM time, so both use 24-hour times. |
| Two Django strings overridden (`language.py`, `DJANGO_GAPS`) | Django's Malay lacks the "password too short" message and abbreviates March as "Mar" instead of "Mac". |

## Data changes

- `0024` adds `Profile.language` and `Notification.message_data`.
- `0025` converts stored English notifications. It only converts a message if it can rebuild the exact sentence. All 15 in the dev database converted. Backup taken first: `db-backup-pre-translation-2026-12-13.sqlite3` (git-ignored).

## Layout fixes found on the way

Both were there before this work and also happened in English:

- Circle pages scrolled sideways on phones when an outing row had several badges. Badges now wrap under the title.
- The signed-in header wrapped to two rows below about 380 px. The brand name is now visually hidden there; the logo stays and screen readers still read the name.

## Verification

- 844 tests pass (803 existing + 41 new).
- `test_full_translation.py` includes a **pseudo-locale crawl**: every translation is wrapped in brackets, each main page is opened signed out, as owner, participant and stranger, and any English left outside the brackets fails the test.
- Playwright against a scratch database, 3 languages, 320 to 1400 px: no sideways overflow, one-row header, no script errors on any page. Map popups, upload labels and copy messages checked in Malay and Chinese.

## Remaining edge cases

- **Nobody fluent has reviewed the wording.** Claude wrote the Malay and Chinese. Have a native speaker read both `.po` files before launch.
- Old reminders with an English date inside, or any wording `0025` doesn't recognise, stay in English.
- Switching language on a half-filled form loses what was typed, because the page reloads.
- Names, titles, comments and captions are shown as typed. They are never translated.
- The embedded Google map picks its own language.
- Still English on purpose: admin customisations, command output, deploy checks, and chat API errors only a developer would see.
- Headings in Chinese use the system font, because Bricolage Grotesque has no Chinese characters.
