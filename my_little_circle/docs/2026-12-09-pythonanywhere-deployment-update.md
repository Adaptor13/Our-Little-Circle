# 2026-12-09 — PythonAnywhere deployment and update guide

This replaces the deploy steps in `2026-12-07-pythonanywhere-deployment-prep.md`. It covers deploying for the first time and updating the live site, and it records what was changed to make the app production-ready for email and password resets.

Replace `<username>` with your PythonAnywhere username everywhere below. Your site is `https://<username>.pythonanywhere.com`.

> ## ⚠️ Heads-up: the Free tier has no outbound SMTP
>
> On a **free** PythonAnywhere account, outgoing internet access is limited to an allowlist of HTTPS sites ("Paid accounts have unrestricted access", per the [allowlist page](https://www.pythonanywhere.com/whitelist/)). Direct SMTP connections on ports **587/465**, to Gmail or anyone else, **will not work**. Password reset emails then fail with a connection timeout, and the visitor still sees "Check your inbox" (the page never reveals failures). The error only shows up in the error log.
>
> You have two options:
> 1. **Stay on the free tier and use an HTTPS email API.** This app has a built-in **Brevo** backend (`DJANGO_EMAIL_BACKEND=brevo`). `api.brevo.com` is on the free allowlist, and Brevo's free plan sends 300 emails a day. See **Option A**. (SendGrid, Mailgun, Postmark, Resend, Mailjet and SparkPost APIs are on the allowlist too, but only Brevo is built in.)
> 2. **Upgrade to a paid plan.** Any SMTP server works, such as Gmail with an App Password. See **Option B**.
>
> Whichever you pick, run `python manage.py send_test_email you@example.com` on the server. It shows the real error if sending fails.

---

## 1. Audit: what was checked and changed

| Area | Status before | Change |
|---|---|---|
| `DEBUG` | `False` unless `DJANGO_DEBUG=True` | Unchanged. A missing `.env` can never give a debug server. |
| `SECRET_KEY` | A missing key, one under 50 characters, or a `django-insecure-` key is refused when DEBUG is off | Unchanged. |
| `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` | From the environment | New deploy check **outings.W003**: every public host in `ALLOWED_HOSTS` needs `https://host` in `CSRF_TRUSTED_ORIGINS`, or logins fail with "CSRF verification failed". |
| HTTPS | Secure cookies on, `SECURE_SSL_REDIRECT` off, HSTS opt-in | `DJANGO_SECURE_COOKIES=` (blank) now keeps cookies **secure**; before, a blank value turned them off. Redirecting to HTTPS is done by PythonAnywhere's **Force HTTPS** toggle. |
| Email backend | `console` or a full dotted path; SMTP with **no timeout** | Short names: `console`, `smtp`, `brevo`. SMTP gets `DJANGO_EMAIL_TIMEOUT` (default 10 s), so a blocked port can't hang a request, and `DJANGO_EMAIL_USE_SSL` for port 465. A blank `DJANGO_EMAIL_USE_TLS=` keeps TLS **on**. |
| Free-tier email | Impossible (SMTP is blocked) | New `outings.mail.BrevoEmailBackend`: Brevo's HTTPS API, standard library only, no new package. |
| Email checks | `outings.E001` (console mailer in production) | Added **E002** (Brevo with no API key), **W001** (placeholder `DEFAULT_FROM_EMAIL`, which providers reject) and **W004** (SMTP with no host or user). |
| Reset links | Scheme from `request.is_secure()` only | Links also use `https` whenever `SITE_URL` does, so they stay https behind a TLS-terminating proxy. **W002** flags a non-https or localhost `SITE_URL`. |
| Logging | None configured. With DEBUG off, 500 tracebacks and failed emails went only to `mail_admins`, and `ADMINS` is empty | `LOGGING` sends errors to **stderr**, which PythonAnywhere writes to the **error log**. 404s stay quiet. `DJANGO_LOG_LEVEL` sets the app's level (default WARNING). |
| Diagnosing email | None | `manage.py send_test_email <address>` sends one email and prints the real error, with a free-tier hint. |
| Static files | WhiteNoise right after `SecurityMiddleware`; `CompressedStaticFilesStorage`; `STATIC_ROOT=staticfiles/` | Unchanged. Verified with `DEBUG=False`: 134 files collected; `app.css` served gzipped with `Cache-Control: max-age=60, public`. |
| Media | `MEDIA_URL=/media/`, `MEDIA_ROOT=media/`; Django serves it only when DEBUG is on | Unchanged. In production, map `/media/` in the Web tab (step 4.5). |
| `requirements.txt` | `Django==6.1.2`, `pillow==13.0.0`, `whitenoise==6.12.0` | Unchanged: pinned, minimal, standard-library networking. Django 6.1 needs **Python 3.12 or newer**. |
| Git hygiene | `.env`, databases, `media/`, `staticfiles/`, venv files, caches and `.playwright-mcp/` are ignored | Verified with `git check-ignore`, including a `db-backup-*.sqlite3` backup. Nothing sensitive is tracked. |
| Database | SQLite, `db.sqlite3` | Migrations 0016–0019 (outing UUIDs) apply on the first update after commit `b318176`. Back up first (step 5.2). |

Tests: `outings/tests/test_deployment.py` (31 tests) covers:
- mailer selection, run in a subprocess against the real settings;
- `check --deploy` with a PythonAnywhere-style environment;
- the Brevo payload, errors and key redaction;
- `send_test_email`;
- https reset links, and a failed send being logged without reaching the visitor;
- logging, `.env.example`, `requirements.txt` and this guide.

### `check --deploy` with a complete production `.env`

```
?: (security.W005) You have not set the SECURE_HSTS_INCLUDE_SUBDOMAINS setting to True.
?: (security.W008) Your SECURE_SSL_REDIRECT setting is not set to True.
?: (security.W021) You have not set the SECURE_HSTS_PRELOAD setting to True.
System check identified 3 issues (0 silenced).
```

All three are intentional:
- **W008:** PythonAnywhere's **Force HTTPS** toggle redirects at the proxy, before Django runs. That avoids redirect loops when the proxy doesn't tell Django the request was https.
- **W005 / W021:** `<username>.pythonanywhere.com` is a subdomain of a shared domain you don't control, so you must not send `includeSubDomains` or ask to be preloaded. The per-host HSTS header (`DJANGO_SECURE_HSTS_SECONDS=31536000`) is still sent.

If you see **W004** too, you haven't set HSTS yet. Turn it on once https works (step 4.6). Any `outings.*` error or warning means the `.env` is incomplete. Each message names the variable to fix.

---

## 2. Before you push: local checks (Windows PowerShell)

```powershell
cd "C:\Users\Justin Cheah\myworld\my_little_circle"
..\Scripts\python.exe manage.py test                          # all tests must pass
..\Scripts\python.exe manage.py check
..\Scripts\python.exe manage.py makemigrations --check --dry-run   # "No changes detected"
```

## 3. Push to GitHub

```powershell
cd "C:\Users\Justin Cheah\myworld"
git status                       # confirm no .env, *.sqlite3, media/ or staticfiles/ listed
git add my_little_circle
git status                       # re-check what's staged
git commit -m "Add email password reset, Brevo mailer and PythonAnywhere production config"
git push origin main
```

`.gitignore` keeps `.env`, the database, uploads and the virtualenv out of git, but check `git status` anyway. If you ever see `.env` staged, run `git restore --staged my_little_circle/.env`.

---

## 4. First deployment (skip to step 5 if the site already exists)

### 4.1 Get the code and a virtualenv (PythonAnywhere: Consoles → Bash)

```bash
git clone https://github.com/Adaptor13/Our-Little-Circle.git ~/myworld
cd ~/myworld/my_little_circle
python3.13 -m venv ~/.virtualenvs/circle      # or python3.12 if 3.13 isn't offered
source ~/.virtualenvs/circle/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 4.2 Create `.env` on the server

```bash
cp .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
nano .env
```

Set these values and leave the rest as they are. Save with Ctrl+O, Enter, then exit with Ctrl+X.

```ini
DJANGO_DEBUG=False
DJANGO_SECRET_KEY=<paste the generated key>
DJANGO_ALLOWED_HOSTS=<username>.pythonanywhere.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://<username>.pythonanywhere.com
DJANGO_TIME_ZONE=Asia/Kuala_Lumpur
SITE_URL=https://<username>.pythonanywhere.com
DJANGO_SECURE_HSTS_SECONDS=0            # set to 31536000 after step 4.6 works

# Email: choose Option A (free tier) or Option B (paid plan) in section 6
DJANGO_EMAIL_BACKEND=brevo
BREVO_API_KEY=<your Brevo API key>
DEFAULT_FROM_EMAIL=Our Little Circle <the-address-you-verified-in-brevo@example.com>
```

Then lock the file down: `chmod 600 .env`.

### 4.3 Database, static files, admin

```bash
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser          # give it an email so you can reset its password
python manage.py check --deploy           # expect only W005/W008/W021 (see section 1)
python manage.py send_test_email you@example.com
```

### 4.4 Create the web app (Web tab)

1. Click **Add a new web app**, then **Manual configuration** (not "Django"), then pick the **same Python version** as your virtualenv.
2. **Virtualenv**: `/home/<username>/.virtualenvs/circle`
3. **Source code** and **Working directory**: `/home/<username>/myworld/my_little_circle`
4. **WSGI configuration file**: click the link (`/var/www/<username>_pythonanywhere_com_wsgi.py`) and replace **everything** in it with:

   ```python
   import os
   import sys

   path = "/home/<username>/myworld/my_little_circle"
   if path not in sys.path:
       sys.path.insert(0, path)

   os.environ["DJANGO_SETTINGS_MODULE"] = "my_little_circle.settings"

   from django.core.wsgi import get_wsgi_application
   application = get_wsgi_application()
   ```

   `settings.py` loads `.env` from the project folder itself, so don't put secrets in this file.

### 4.5 Static and media mappings (Web tab → Static files)

| URL | Directory |
|---|---|
| `/static/` | `/home/<username>/myworld/my_little_circle/staticfiles` |
| `/media/` | `/home/<username>/myworld/my_little_circle/media` |

- **`/media/` is required.** With `DEBUG=False`, Django doesn't serve uploads, so without this mapping banners and photos show as broken.
- **`/static/` is optional**, because WhiteNoise serves it anyway. The mapping is a little faster.

### 4.6 HTTPS and go live

1. In the Web tab's **Security** section, turn **Force HTTPS** on.
2. Click the green **Reload** button.
3. Visit `https://<username>.pythonanywhere.com`, log in and open an outing.
4. Once https works, set `DJANGO_SECURE_HSTS_SECONDS=31536000` in `.env` and **Reload** again.

---

## 5. Updating the live site (every release, including this one)

> For later releases, follow the shorter [`pythonanywhere-deploy.md`](pythonanywhere-deploy.md).

### 5.1 Pull the code (Bash console)

```bash
cd ~/myworld
git pull origin main
source ~/.virtualenvs/circle/bin/activate
cd my_little_circle
pip install -r requirements.txt
```

### 5.2 Back up the database, then migrate

```bash
cp db.sqlite3 db-backup-$(date +%F).sqlite3       # git-ignored; delete old backups now and then
python manage.py migrate
python manage.py collectstatic --noinput
```

### 5.3 New `.env` values in this release

Compare with the template (`diff <(grep -o '^[A-Z_]*=' .env.example | sort) <(grep -o '^[A-Z_]*=' .env | sort)` lists missing names), then `nano .env` and add:

```ini
DJANGO_EMAIL_BACKEND=brevo              # or smtp on a paid plan (section 6)
BREVO_API_KEY=<your Brevo API key>
DEFAULT_FROM_EMAIL=Our Little Circle <verified-sender@example.com>
DJANGO_EMAIL_TIMEOUT=10
PASSWORD_RESET_TIMEOUT_HOURS=24
SITE_URL=https://<username>.pythonanywhere.com
```

### 5.4 Check, test email, reload

```bash
python manage.py check --deploy                  # only W005/W008/W021 expected
python manage.py send_test_email you@example.com # must say "Sent a test email"
```

Then click **Reload** in the Web tab. Code changes don't apply until you do.

### 5.5 After this release: accounts without email

Accounts created before this release have no email, so they can't reset a password. When they log in, they see a note asking them to add one in their profile. An admin can also fill emails in at `/admin/` → Users. Each address can belong to only one account.

---

## 6. Email setup

### Option A: Brevo over HTTPS (works on the free tier)

1. Sign up at brevo.com (the free plan allows 300 emails a day).
2. **Senders, Domains & Dedicated IPs → Senders → Add a sender**: add the address you'll send from and click the confirmation link Brevo emails you. Without a verified sender, Brevo rejects every message.
3. **SMTP & API → API keys → Generate a new API key.** Copy it; it starts with `xkeysib-`.
4. In `.env`:
   ```ini
   DJANGO_EMAIL_BACKEND=brevo
   BREVO_API_KEY=xkeysib-...
   DEFAULT_FROM_EMAIL=Our Little Circle <that-verified-address@example.com>
   ```
5. Run `python manage.py send_test_email you@example.com`, then **Reload**.

Mail sent from a free address such as Gmail through Brevo may land in spam. If you own a domain, authenticate it in Brevo (DKIM/SPF) and send from it.

### Option B: SMTP (paid PythonAnywhere plans only)

Gmail, using an App Password, never your real password:
1. Google Account → **Security** → turn on **2-Step Verification**.
2. Then **App passwords** → create one called "Our Little Circle" and copy the 16 characters.
3. In `.env`:
   ```ini
   DJANGO_EMAIL_BACKEND=smtp
   DJANGO_EMAIL_HOST=smtp.gmail.com
   DJANGO_EMAIL_PORT=587
   DJANGO_EMAIL_USE_TLS=True
   DJANGO_EMAIL_HOST_USER=you@gmail.com
   DJANGO_EMAIL_HOST_PASSWORD=<16-character app password, no spaces>
   DEFAULT_FROM_EMAIL=Our Little Circle <you@gmail.com>
   ```

For other providers, use their host and port. For port 465 set `DJANGO_EMAIL_USE_SSL=True`; TLS is then switched off automatically.

### Notification emails

These are optional and separate from resets. Set `NOTIFICATION_EMAILS_ENABLED=True` once email works. Members still opt in on their profile. Brevo's free limit of 300 a day is shared between resets and notifications.

---

## 7. Check the live site

- [ ] `https://<username>.pythonanywhere.com` loads with the full styling, which means static files work.
- [ ] An outing with a banner or gallery shows its images, which means `/media/` is mapped.
- [ ] Log in and log out work, with no "CSRF verification failed".
- [ ] **Forgot your password?** sends an email. Its link starts with `https://<username>.pythonanywhere.com/accounts/reset/` and lets you set a new password.
- [ ] `http://` redirects to `https://`.
- [ ] An unknown URL shows the site's own 404 page, not a Django debug page.

## 8. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Reset email never arrives; error log shows `TimeoutError`, `[Errno 101] Network is unreachable` or `SMTPServerDisconnected` | SMTP on the free tier is blocked. Switch to `DJANGO_EMAIL_BACKEND=brevo` (Option A). |
| `send_test_email`: "Email API returned HTTP 401" | Wrong or revoked `BREVO_API_KEY`. |
| `send_test_email`: "HTTP 400 … sender" | `DEFAULT_FROM_EMAIL` isn't a verified Brevo sender. |
| `SMTPAuthenticationError` (Gmail) | You used your normal password, or 2-Step Verification is off. Use an App Password. |
| "CSRF verification failed" when logging in | `DJANGO_CSRF_TRUSTED_ORIGINS` is missing `https://<username>.pythonanywhere.com`. `check --deploy` warns with `outings.W003`. |
| "Bad Request (400)" on every page | `DJANGO_ALLOWED_HOSTS` doesn't include `<username>.pythonanywhere.com`. |
| Site won't start: "DJANGO_SECRET_KEY is not set" or "too weak" | Generate a key (step 4.2) and put it in `.env`. |
| Page has no styling | Run `collectstatic --noinput`, then Reload. |
| Uploaded images are broken | Add the `/media/` static mapping (step 4.5). |
| A change doesn't show up | You didn't click **Reload**. |
| Anything else | Check the **error log** (Web tab → Log files). With this release, Django errors and failed emails are logged there. |

## 9. Free-tier limits that remain

- **Outbound HTTP:** only allow-listed sites. Short map links (`maps.app.goo.gl`) and geocoding may come back "unresolved" or "not found". The app carries on without them.
- **Scheduled tasks:** one daily task. Use it for `python /home/<username>/myworld/my_little_circle/manage.py archive_past_outings`. Reminders (`send_outing_reminders`) need a run every 5–15 minutes, so they need a paid plan.
- **Disk:** 512 MB, shared by the code, the venv, `db.sqlite3` and uploads. Each upload is capped at 5 MB, with up to 6 per outing.
- **Uploads are public by URL:** `/media/` is served without checking permissions. Gallery files get random names. Banners keep their original filename, so a private outing's banner could be found if someone guessed that name. A future change should give banners random names too.

## 10. Rolling back

```bash
cd ~/myworld && git log --oneline -5            # find the previous commit
git checkout <previous-commit> -- my_little_circle
cd my_little_circle
cp db-backup-<date>.sqlite3 db.sqlite3          # only if a migration needs undoing
python manage.py collectstatic --noinput
```

Then click **Reload**. When you're ready to return to the latest code, run `git checkout main -- my_little_circle`.
