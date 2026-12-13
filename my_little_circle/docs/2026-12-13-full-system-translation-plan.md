# Plan: full-system translation (2026-12-13)

Written before the build, from an audit of the code. What was actually built, and why, is in
`docs/2026-12-13-full-system-translation.md`.

## 1. Audit: what exists today

**Works already:** `LocaleMiddleware`, `LANGUAGES` (English, Bahasa Melayu, 简体中文), the globe switcher
(a POST form to `set_language`, returning to the same page), `locale/*/django.po`, and a pure-Python
`compile_translations` (there is no GNU gettext on the dev machine or PythonAnywhere).

**Coverage:** 52 strings: header, footer, login, register, and the delete button on a chat message.

| Area | State before |
|---|---|
| List, detail, form, map, activity, plan-next, circles, friends, invites, requests, notifications, profile pages and their partials | English only |
| Password reset pages, reset email and subject, 404, 500 | English only |
| View messages (`views.py`, `circle_views.py`, `chat_views.py`) | English f-strings, plurals built with `'s'` |
| Forms: labels, help, placeholders, choices, errors; model choices; `maps.py` validation | English only |
| Stored notifications and their emails | Finished English sentences in the database |
| `.ics` description and alarm, share text, QR title | English only |
| JS: `app.js` (copy, share, chat), FilePond labels, map popups, "Use my location" | English literals |
| Dates | English *order* with translated words: `星期六, 十二月 12`; Malay shows `MALAM` ("night") for every PM time |

Django's own messages ("This field is required.", password rules) already have `ms` and `zh_Hans` translations.

**Persistence gaps:** the language cookie is a *session* cookie, so closing the browser forgets the choice. Nothing
is stored on the account, so a new device starts over, and background jobs can't know a member's language.

## 2. Design

### Strings
- **One domain (`django`), English source text as the msgid.** One `.po` per language holds everything: templates,
  Python and JS.
- Templates: `{% translate %}` / `{% blocktranslate trimmed %}`. **Whole sentences** with named placeholders, never
  glued fragments; `count` + `{% plural %}` instead of `|pluralize`.
- Python: `gettext` in functions, `gettext_lazy` at import time (fields, choices, constants), `ngettext` for counts.
  Interpolate *after* translating: `_("“%(title)s” was deleted.") % {...}`, never an f-string.
- **JavaScript:** no second domain and no extra request. `outings/js_strings.py` holds the strings; `base.html` prints
  them as JSON (`json_script`); scripts call `olcText("key", {params})`.
- **Dates and times:** the *format* is translatable too: `{{ d|date:_("D, M j") }}`.
- **User content is never translated** (titles, captions, comments, names, places). Neither is the brand name.

### Stored notifications
Store *what happened*, not only the sentence: a JSON `message_data` = `{msgid, plural, n, params}`, rendered in the
**reader's** language when shown. `message` keeps the English text (admin, search, fallback for old rows). Dates and
status words inside are typed params, so they localise too. Emails use the **recipient's** language.

### Switching and persistence
Order: cookie → browser `Accept-Language` → English (unchanged).
- The cookie lasts a year.
- `Profile.language` remembers the choice: written by the switcher when signed in, filled at sign-up, applied at login
  on a device that has no cookie yet, and used for emails and reminders.
- Language is not in the URL: shared links and stored notification links stay valid for everyone.

### Keeping it maintained
- New `manage.py update_translations`: extracts msgids (templates through Django's own `templatize`, Python through
  `ast`), adds new ones empty, drops unused ones, keeps translations. `--check` fails on missing or unused entries.
- Guard tests: nothing missing, unused or fuzzy; placeholders and HTML tags survive; `.mo` is current; no f-string
  inside `gettext`; **a pseudo-locale crawl** renders every page with marked strings and fails on bare English.

## 3. Affected files

- Settings and routes: `settings.py` (cookie), `my_little_circle/urls.py` (own `set_language` wrapper).
- Python: `models.py`, `forms.py`, `views.py`, `circle_views.py`, `chat.py`, `chat_views.py`, `meetups.py`,
  `notifications.py`, `calendar.py`, `sharing.py`, `maps.py`, `send_outing_reminders.py`, `outings_extras.py`.
- New: `js_strings.py`, `language.py`, `update_translations.py`, one migration (`message_data`, `Profile.language`,
  and filling `message_data` for existing notifications where the sentence can be recognised).
- Every template in `outings/templates/` and `templates/`; `app.js`.
- Tests: `test_i18n.py` (updated), `test_full_translation.py` (new).

## 4. UX flow

1. A visitor sees their browser's language if we have it, else English.
2. They pick another from the globe menu: same page, same filters, new language. It stays across pages, reloads,
   restarts, and log in / log out.
3. Signed in, the choice is saved to the account: the next device and all emails follow it.

## 5. Order of work

Infrastructure → Python → templates → JS → catalogs (Malay, Chinese) → tests → browser check at phone and desktop
widths in each language → docs.

## 6. Out of scope

Django admin customisations, management command output, deploy checks, the chat API's developer errors
(`“after” must be a message id`), and translating what people write.
