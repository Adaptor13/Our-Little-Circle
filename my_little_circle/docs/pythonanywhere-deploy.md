# Updating the live site on PythonAnywhere

For every release after the first. Setting the site up, email and the full troubleshooting table are in [`2026-12-09-pythonanywhere-deployment-update.md`](2026-12-09-pythonanywhere-deployment-update.md).

Replace `<username>` with your PythonAnywhere username. The commands use the paths from the setup guide:

| What | Path |
|---|---|
| Repository | `~/myworld` |
| Project (has `manage.py`, `.env`, `db.sqlite3`) | `~/myworld/my_little_circle` |
| Virtualenv | `~/.virtualenvs/circle` |

If yours differ, the **Web** tab shows the real ones under *Source code* and *Virtualenv*.

## 1. On your PC (PowerShell)

### Check

```powershell
cd "C:\Users\Justin Cheah\myworld\my_little_circle"
..\Scripts\python.exe manage.py makemigrations --check --dry-run    # No changes detected
..\Scripts\python.exe manage.py update_translations --check         # 0 new, 0 unused, 0 to translate
..\Scripts\python.exe manage.py compile_translations --check        # Translations are up to date
..\Scripts\python.exe -m pip freeze                                 # compare with requirements.txt
..\Scripts\python.exe manage.py test                                # about 11 minutes, must end in OK
```

`requirements.txt` lists only Django, Pillow and WhiteNoise. `pip freeze` also shows what those install (asgiref, sqlparse, tzdata), which is fine.

`check --deploy` belongs on the server, where the real `.env` is (step 2). Run here, it reports your development settings.

### Commit and push

```powershell
cd "C:\Users\Justin Cheah\myworld"
git add my_little_circle
git status                # no .env, *.sqlite3, media/, staticfiles/ or hero-bg.jpg
git commit -m "Describe the release"
git push origin main
```

"LF will be replaced by CRLF" warnings are harmless.

## 2. On PythonAnywhere (Consoles → Bash)

```bash
cd ~/myworld
source ~/.virtualenvs/circle/bin/activate
git status --short                              # should print nothing
git pull origin main
cd my_little_circle
pip install -r requirements.txt
cp db.sqlite3 db-backup-$(date +%F-%H%M).sqlite3
python manage.py migrate
python manage.py compile_translations --check
python manage.py collectstatic --noinput
python manage.py check --deploy
```

- **Backup:** git-ignored. Delete old ones now and then; the free plan has 512 MB.
- **Translations:** the `.mo` files are in git, so there is nothing to compile. Don't use `compilemessages`: it needs GNU gettext and stops with "Can't find msgfmt" where that isn't installed. If the check says a file is stale, run `python manage.py compile_translations`.
- **`check --deploy`:** `security.W005`, `W008` and `W021` are expected. `W004` means `DJANGO_SECURE_HSTS_SECONDS` isn't set. Any `outings.*` message names the `.env` value to fix.

## 3. Reload (Web tab)

1. Under **Static files**, check the mappings:

   | URL | Directory |
   |---|---|
   | `/static/` | `/home/<username>/myworld/my_little_circle/staticfiles` |
   | `/media/` | `/home/<username>/myworld/my_little_circle/media` |

   `/static/` must point to `staticfiles`, not `outings/static`. `/media/` is required, or banners and Memories show as broken.
2. Click the green **Reload** button. Nothing changes until you do: code, templates, translations and the list of static files are read at start-up.

## 4. Look at the site

- The home page, signed out, shows its current design. If it looks old, press Ctrl+F5: CSS file names don't change between releases.
- Switching to Bahasa Melayu and 简体中文 translates the page.
- Log in, open an outing with a banner, and check the picture shows.
- If something fails, open the **error log** in the Web tab.

## If `git pull` refuses

"Your local changes would be overwritten" means a file was edited on the server. See what with `git diff`. To set the edits aside, run `git stash`, then pull again. `.env`, the database, `media/` and `staticfiles/` are ignored by git, so neither command touches them.

## Going back

```bash
cd ~/myworld
git log --oneline -5                                        # find the commit that worked
git checkout <commit> -- my_little_circle
cd my_little_circle
cp db-backup-<date-time>.sqlite3 db.sqlite3                 # only if a migration must be undone; loses anything added since
python manage.py collectstatic --noinput
```

Then **Reload**. To return to the newest code: `cd ~/myworld && git checkout HEAD -- my_little_circle && git pull origin main`, then steps 2 and 3.

## Release notes: 2026-12-14

- **Migration 0027** adds the optional outing capacity. Existing outings get no limit. No new packages and no new `.env` values since `8d62e25`.
- **New static files:** the landing photo (`outings/img/hero-*.webp`) and a changed `app.css`, so `collectstatic` is needed.
- Rehearsed on 2026-12-14 in a scratch copy with production settings: a database at 0026 upgraded, 137 static files collected, and the photo, the CSS and the Malay page were served.
