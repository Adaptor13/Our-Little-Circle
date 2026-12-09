# 2026-12-07 — PythonAnywhere deployment preparation

> **Superseded for deploy steps** by [`2026-12-09-pythonanywhere-deployment-update.md`](2026-12-09-pythonanywhere-deployment-update.md), which adds email for password resets (free-tier SMTP is blocked, so it uses the Brevo HTTPS backend), logging, and the update procedure. The "Free-tier caveats" below said Gmail SMTP works on free accounts; treat that as wrong and follow the new guide.

Goal: make the repository deployable on PythonAnywhere's free tier (`<username>.pythonanywhere.com`) and clean up the local scratch files left behind by the UI polish loop.

## What changed

| Area | Change |
|---|---|
| `requirements.txt` | Added `whitenoise==6.12.0`. |
| `settings.py` › `MIDDLEWARE` | `whitenoise.middleware.WhiteNoiseMiddleware` sits right after `SecurityMiddleware` and before `SessionMiddleware`. |
| `settings.py` › static | `STATIC_ROOT = BASE_DIR / "staticfiles"`. `STORAGES["staticfiles"]` is `whitenoise.storage.CompressedStaticFilesStorage` (gzip/brotli, no hashing). The manifest variant was skipped because tests run with DEBUG=False and no collected manifest, which makes `{% static %}` raise. |
| `settings.py` › security | New `DJANGO_SECURE_HSTS_SECONDS` (default 0, read only when DEBUG is off). |
| `settings.py` › email | `MAILERS["default"]` comes from `DJANGO_EMAIL_BACKEND`, which falls back to console when empty. The SMTP backend reads its options from `DJANGO_EMAIL_HOST/PORT/HOST_USER/HOST_PASSWORD/USE_TLS`. This matters because Django 6.1's `check --deploy` treats a console backend as an **error** (`mail.E001`). |
| Unchanged on purpose | `DEBUG` (False unless `DJANGO_DEBUG` is true), `SECRET_KEY` (refuses a missing, short or `django-insecure-` key when DEBUG is off), env-driven `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`, and `MEDIA_URL = "/media/"` with `MEDIA_ROOT = BASE_DIR / "media"`. |
| `.env.example` | Documents the HSTS and email variables. All values are empty or safe. |
| `.gitignore` (root and project) | Added `staticfiles/` to the root file and `.claude/*.local.md` to both. |
| Tests | New `DeploymentSettingsTests` (middleware order, static and media paths, pinned WhiteNoise). The gitignore test now also requires `staticfiles/`. The suite has 305 tests. |

## Cleanup

- `git rm my_little_circle/.claude/ralph-loop.local.md`: stale Ralph Loop state (`active: true`) that had been committed. The ignored copy in `myworld/.claude/` was deleted too.
- Deleted `myworld/.playwright-mcp/` (UI-loop screenshots, about 16 MB), `my_little_circle/.playwright-mcp/`, and every `__pycache__/` in the project.
- Kept `.env`, `db.sqlite3`, `media/` and the venv (`Scripts/`, `Lib/`, `Include/`, `pyvenv.cfg`).

## Verification

- `manage.py test`: 305 tests, OK. `check` and `makemigrations --check` are clean.
- Ran with `DJANGO_DEBUG=False`, a throwaway generated key, `DJANGO_ALLOWED_HOSTS=testuser.pythonanywhere.com` and `DJANGO_CSRF_TRUSTED_ORIGINS=https://testuser.pythonanywhere.com`:
  - `collectstatic --noinput` copied and post-processed 134 files (`staticfiles/outings/css/app.css` plus `.gz`, and the admin files). `staticfiles/` was deleted afterwards.
  - `check --deploy` with the console mailer: **mail.E001**, W004 and W008.
  - `check --deploy` with the SMTP backend and HSTS set: **0 errors**. Three warnings remain, all expected:
    - W008 (SSL redirect): handled by PythonAnywhere's *Force HTTPS* toggle instead, which avoids proxy redirect loops.
    - W005/W021 (HSTS subdomains and preload): must stay off on the shared `pythonanywhere.com` parent domain.

## Deploying on PythonAnywhere

**Bash console**

```bash
git clone https://github.com/Adaptor13/Our-Little-Circle.git ~/myworld
cd ~/myworld/my_little_circle
python3.13 -m venv ~/.virtualenvs/circle
source ~/.virtualenvs/circle/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
nano .env        # set the values below
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser
```

`.env` on PythonAnywhere:

```ini
DJANGO_DEBUG=False
DJANGO_SECRET_KEY=<paste the generated key>
DJANGO_ALLOWED_HOSTS=<username>.pythonanywhere.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://<username>.pythonanywhere.com
DJANGO_TIME_ZONE=Asia/Kuala_Lumpur
SITE_URL=https://<username>.pythonanywhere.com
```

**Web tab**

1. Click *Add a new web app*, then *Manual configuration*, then *Python 3.13*. Django 6.1 needs Python 3.12 or later.
2. *Virtualenv*: `/home/<username>/.virtualenvs/circle`
3. *Source code*: `/home/<username>/myworld/my_little_circle`
4. *WSGI configuration file*: replace its contents with
   ```python
   import os, sys
   path = "/home/<username>/myworld/my_little_circle"
   if path not in sys.path:
       sys.path.insert(0, path)
   os.environ["DJANGO_SETTINGS_MODULE"] = "my_little_circle.settings"
   from django.core.wsgi import get_wsgi_application
   application = get_wsgi_application()
   ```
   `settings.py` loads `.env` from the project folder on its own, so no env code is needed here.
5. *Static files*: URL `/media/`, directory `/home/<username>/myworld/my_little_circle/media`. Optionally also map `/static/` to `.../my_little_circle/staticfiles`. WhiteNoise serves it either way.
6. Turn on *Force HTTPS*, then click *Reload*.

**Updating later:** `cd ~/myworld && git pull`, activate the venv, `pip install -r my_little_circle/requirements.txt`, then `migrate` and `collectstatic --noinput`, then *Reload*.

## Free-tier caveats

- Outbound HTTP only reaches allow-listed sites, so short-link resolution and geocoding may fail. The app already treats those as "unresolved"/"not found" and carries on.
- One daily scheduled task: use `python /home/<username>/myworld/my_little_circle/manage.py archive_past_outings`. `send_outing_reminders` needs a run every 5–15 min, which requires a paid plan.
- Email: leave `NOTIFICATION_EMAILS_ENABLED=False`, or set an SMTP provider (`DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` plus the host and credentials). Free accounts can only reach allow-listed SMTP hosts, such as Gmail.
- Disk quota is 512 MB, and uploads are capped at 5 MB × 6 per outing.
