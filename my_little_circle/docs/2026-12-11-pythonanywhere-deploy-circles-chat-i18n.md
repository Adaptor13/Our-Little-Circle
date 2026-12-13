# 2026-12-11: Deploying circles, RSVP deadlines, chat and i18n to PythonAnywhere

This is the update for the release that adds circles and invites, auto-invite, RSVP deadlines, outing chat (with bubbles, paging, deletion sync, rate limit and unread counts), the Circles icon and the language switcher. First-time setup, email and troubleshooting are in `2026-12-09-pythonanywhere-deployment-update.md`.

Replace `<username>` with your PythonAnywhere username. Paths assume that guide's layout: code in `~/myworld/my_little_circle`, virtualenv in `~/.virtualenvs/circle`.

## What this release changes on the server

| | |
|---|---|
| Migrations | **0020 → 0023** (circles, auto-invite, RSVP deadline + chat, invitations + chat reads). They add tables and columns only, with no data rewrites. |
| Requirements | Unchanged (Django 6.1.2, Pillow 13.0.0, WhiteNoise 6.12.0). |
| `.env` | No new variables. |
| Settings | `LocaleMiddleware`, `LANGUAGES` (en / ms / zh-hans), `LOCALE_PATHS`; new URL `/i18n/setlang/`. |
| Translations | `locale/*/LC_MESSAGES/django.po` **and the compiled `.mo` are committed**, so there's nothing to compile on the server. |
| Static | `app.css` and `app.js` changed, so `collectstatic` is required. |
| Scheduled task | `send_outing_reminders` now also sends the "RSVPs close tomorrow" notice. |

## 0. Before deploying (local PowerShell)

```powershell
cd "C:\Users\Justin Cheah\myworld\my_little_circle"
..\Scripts\python.exe manage.py test                              # expect: OK (803 tests)
..\Scripts\python.exe manage.py makemigrations --check --dry-run  # "No changes detected"
..\Scripts\python.exe manage.py compile_translations --check     # "Translations are up to date."
cd ..
git status -sb                                                    # clean, and "main...origin/main" with no "ahead"
```

If `git status` says `ahead`, run `git push origin main`.

## 1. Back up the live database (PythonAnywhere → Consoles → Bash)

Do this **before** pulling, and keep the file name: rollback depends on it.

```bash
cd ~/myworld/my_little_circle
source ~/.virtualenvs/circle/bin/activate
python manage.py showmigrations outings | tail -6     # note the last [X]: expect 0019
git -C ~/myworld rev-parse --short HEAD                # note the current commit (rollback target)
sqlite3 db.sqlite3 ".backup 'db-backup-pre-circles-chat-i18n-$(date +%F-%H%M).sqlite3'"
ls -lh db.sqlite3 db-backup-pre-circles-chat-i18n-*.sqlite3   # sizes should match closely
```

- `sqlite3 .backup` takes a consistent copy even if the site is serving a request.
- If the `sqlite3` CLI isn't available, use `cp db.sqlite3 db-backup-pre-circles-chat-i18n-$(date +%F-%H%M).sqlite3`. Pick a quiet moment, because `cp` can catch a write halfway.
- `db-backup-*.sqlite3` is git-ignored. Check disk space with `du -sh ~` (the free tier has 512 MB).

## 2. Pull the code and check dependencies

```bash
cd ~/myworld
git status --short                         # must be empty; a modified tracked file blocks the pull
git pull origin main
source ~/.virtualenvs/circle/bin/activate
cd my_little_circle
pip install -r requirements.txt            # should say "Requirement already satisfied" for all three
python -c "import django; print(django.get_version())"   # 6.1.2
```

## 3. Migrate

```bash
python manage.py migrate --plan            # expect outings.0020 … 0023, nothing else
python manage.py migrate
python manage.py showmigrations outings | tail -5         # 0020–0023 now [X]
```

Don't reload yet if `migrate` printed a traceback: go to **Rollback**.

## 4. Translations: verify, don't compile

```bash
python manage.py compile_translations --check    # "Translations are up to date."
```

- **Skip `compilemessages`.** The `.mo` files are committed, and `compilemessages` needs GNU `msgfmt`. Even where `msgfmt` exists, it would rewrite the committed `.mo` with different bytes, leaving the working tree dirty and blocking the next `git pull`.
- If `--check` reports "Out of date", the `.mo` wasn't rebuilt before committing. Run `python manage.py compile_translations` once here, and fix it locally later.

## 5. Static files and checks

```bash
python manage.py collectstatic --noinput
grep -c "chat-stack" staticfiles/outings/css/app.css     # ≥ 1 means the new CSS is collected
python manage.py check --deploy                         # only security.W005/W008/W021 expected
python manage.py send_outing_reminders --dry-run        # ends "Reminders would send: N. RSVP notices would send: M."
```

## 6. Reload (Web tab)

1. Open the **Web** tab and click the green **Reload `<username>.pythonanywhere.com`** button.
2. In the same tab, open the **Error log** link and keep it open for the smoke checks.

Nothing changes in the WSGI file, the virtualenv path, or the static and media mappings.

## 7. Smoke checks

### From the Bash console (no login needed)

```bash
SITE=https://<username>.pythonanywhere.com
curl -s -o /dev/null -w "%{http_code}\n" $SITE/                                          # 200
curl -s -H "Accept-Language: ms" $SITE/accounts/login/ | grep -o '<html lang="[^"]*"'      # lang="ms"
curl -s -H "Accept-Language: zh-CN" $SITE/accounts/login/ | grep -o '<html lang="[^"]*"'   # lang="zh-hans"
curl -s $SITE/accounts/login/ | grep -c 'data-testid="language-option-'                    # 3
curl -sI $SITE/accounts/login/ | grep -i '^vary'                                           # includes Accept-Language
curl -s -o /dev/null -w "%{http_code}\n" "$SITE/i18n/setlang/?language=ms"                 # 302, and sets no cookie (GET never switches)
tail -n 30 /var/log/<username>.pythonanywhere.com.error.log                                # no new tracebacks since Reload
```

### In the browser

Do a **hard refresh** (Ctrl+F5) first: `app.css` isn't fingerprinted and WhiteNoise lets browsers cache it for 60 s. Use two accounts: **A** (organizer) and **B** (A's friend, in a private window).

**Header and language**
- [ ] The Circles nav item shows **two interlocking rings**, not the star (My outings keeps the star).
- [ ] Click the globe, then **Bahasa Melayu**. You stay on the same page, it's in Malay ("Acara saya", "Bulatan", "Log keluar"), and the menu ticks the current language. Try 简体中文 too, then switch back to English.
- [ ] Signed out on a phone (or a 390 px window): the header is one row; Log in is in the ☰ menu.
- [ ] At about 800 px wide, signed in: the header is one row with no sideways scroll.

**Circles and invitations**
- [ ] A invites B to a circle. B gets a notification and sees it under **Circles → Invitations**. B isn't a member yet: opening the circle's URL gives a 404.
- [ ] B accepts and lands on the circle page. A gets "joined your circle". If the circle has upcoming outings with auto-invite on, B is invited to them.

**RSVP deadline**
- [ ] A edits a **public** outing and sets "RSVP by" to tomorrow. The outing card shows a marigold **RSVP by tomorrow** badge, and the detail page shows the date.
- [ ] Run `python manage.py send_outing_reminders --dry-run` in the console. It lists "Would send RSVP notice: <title>". Without `--dry-run` it sends once; a second run sends 0.
- [ ] An outing whose deadline is past shows **RSVPs closed**, and a third account can't request to join.

**Outing chat** (on an outing A and B both belong to)
- [ ] B's own messages are on the **right** in the light green tint, with no avatar. A's are on the **left** with avatar and name. The same is true the other way round in A's window.
- [ ] A sends a message; it appears in B's open tab within about 25 s without a reload.
- [ ] A deletes it; it disappears from B's open tab on the next poll.
- [ ] B sends 11 messages in quickly. The 11th shows "You're sending messages quickly. Try again in N seconds." and the text stays in the box. Delete the test messages afterwards.
- [ ] With more than 50 messages, **Load older messages** appears at the top, loads earlier ones without jumping, and ends with "This is the start of the chat."
- [ ] A posts while B is on the outing list. B's card shows **1 new message**; opening the outing shows "1 new since your last visit", and the badge clears.

**Logs**
- [ ] **Web tab → Error log:** no new tracebacks.
- [ ] **Server log:** no worker restarts or `OperationalError: no such table` (that one means `migrate` didn't run against this `db.sqlite3`).

## 8. Scheduled task (Tasks tab)

- **Paid plan:** the existing `send_outing_reminders` task, every 5–15 minutes, now covers RSVP notices too. Nothing to change.
- **Free tier (one daily task):** chain it onto the daily archive task so RSVP notices still go out. They're "closes tomorrow", so once a day is enough. Start-time reminders still need a paid plan to be on time.

  ```bash
  cd /home/<username>/myworld/my_little_circle && /home/<username>/.virtualenvs/circle/bin/python manage.py archive_past_outings && /home/<username>/.virtualenvs/circle/bin/python manage.py send_outing_reminders
  ```

## Rollback

Code and database **always go back together**. Migration 0021 adds `Outing.auto_invite_circle_members` as a NOT NULL column with no database default, so the old code running on the new schema fails whenever someone creates an outing.

1. **Keep the evidence:** `cp db.sqlite3 db-failed-$(date +%F-%H%M).sqlite3`. Copy the traceback from the error log.
2. **Code:**
   ```bash
   cd ~/myworld
   git checkout <commit-noted-in-step-1> -- my_little_circle
   ```
3. **Database.** Pick one:
   - **Restore the backup** (simplest and safest): `cp my_little_circle/db-backup-pre-circles-chat-i18n-<stamp>.sqlite3 my_little_circle/db.sqlite3`. Anything created after the backup is lost: new outings, chat messages, circles.
   - **Reverse the migrations instead** to keep other changes since deploy. Run this *before* step 2, while the new code is still checked out, because the old code doesn't have the 0020–0023 files:
     ```bash
     cd ~/myworld/my_little_circle && python manage.py migrate outings 0019
     ```
     This **deletes** all circles, invitations, chat messages, RSVP deadlines and auto-invite settings.
4. **Finish:**
   ```bash
   cd ~/myworld/my_little_circle
   python manage.py collectstatic --noinput
   python manage.py check
   ```
   Then click **Reload** in the Web tab and check the error log is clean.
5. **Back to the latest code later:** `git checkout main -- my_little_circle`, then repeat steps 1–7. Your working tree differs from `main` until you do, so `git pull` may refuse until then.

**Templates or CSS only?** If the problem is a template or CSS issue and migrations succeeded, prefer a quick fix pushed and pulled forward over a rollback: the database is fine.
