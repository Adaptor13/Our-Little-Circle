# 2026-12-09 — Email on accounts and a "Forgot your password?" flow

## Problem

Accounts were username + password only. Email was an optional profile field used for notification copies, so anyone who forgot their password had no way back in short of an admin resetting it.

## What was built

| Area | Change |
|---|---|
| Registration | `RegistrationForm` now requires **Email** (`autocomplete="email"`, help text "Used to reset your password if you forget it. Never shown to other members."). |
| Profile | `ProfileForm` email moved above the notifications switch; help text mentions resets. Blank is still allowed. |
| Uniqueness | `forms.clean_account_email()` normalises the domain and rejects an address another account already uses, **ignoring case**. Used by registration and profile. |
| Old accounts | No data migration. Members with no email see an info note on the outing list ("Add an email address to your profile so you can reset your password…") linking to profile edit (`needs_email`). |
| Login | "Forgot your password?" link beside the Password label. |
| Step 1 `/accounts/password_reset/` | `CirclePasswordResetView` (Django's `PasswordResetView`) with a styled `CirclePasswordResetForm`. |
| Step 2 `/accounts/password_reset/done/` | FBV `password_reset_done`: "Check your inbox", link lifetime, resend link. In DEBUG with the console mailer it adds "Local development: emails print in the terminal running `manage.py runserver`". |
| Email | `password_reset_subject.txt` ("Reset your Our Little Circle password") and plain-text `password_reset_email.txt`: greeting, link, **your username**, expiry, "ignore if this wasn't you". |
| Step 3 `/accounts/reset/<uidb64>/<token>/` | `CirclePasswordResetConfirmView` + `CircleSetPasswordForm` (New password / Confirm, Show toggle, the same validators as registration). Invalid, used or expired links show "This link has expired" with "Send a new link". |
| Step 4 `/accounts/reset/done/` | Django's `password_reset_complete` URL with our "Password changed" template. |
| Dev mail | `outings/mail.py`: `ReadableConsoleEmailBackend` is the default mailer; `outings.E001` deploy check. |
| Settings | `PASSWORD_RESET_TIMEOUT` from `PASSWORD_RESET_TIMEOUT_HOURS` (default 24, minimum 1). `.env.example` and `.env` document the email block. |

All pages use `.auth-shell`/`.auth-card` and `_auth_brand.html`, so they match login and register. No new CSS, no new dependency.

## Decisions and why

- **Django's built-in views, not hand-rolled tokens.** `PasswordResetTokenGenerator` hashes the user's password hash, last login and timestamp, so a link dies once used, once the password changes, or after `PASSWORD_RESET_TIMEOUT`. The confirm view already swaps the token from the URL into the session (`/set-password/`) so it doesn't leak through `Referer`. The classes are thin subclasses, routed **before** `django.contrib.auth.urls` with the same URL names (the same pattern as `CircleLoginView`), so `{% url 'password_reset' %}` and the email's `password_reset_confirm` resolve to ours.
- **No account enumeration.** A known, unknown, inactive or unusable-password address all land on the same "Check your inbox" page, worded "If an account uses that email…". The registration and profile forms *do* say an address is taken: that's needed to keep emails unique, and they're the normal trade-off every signup form makes.
- **One email, one account.** `auth.User.email` isn't unique, and Django emails a reset link to *every* active account matching the address. Two accounts sharing an address would let one person reset the other's password, so the forms enforce case-insensitive uniqueness. A DB constraint would need a custom user model or a migration on `auth_user`. That's out of proportion here, and existing duplicate blanks must stay allowed.
- **The email states the username.** Login is by username, and people who forget a password often forget the username too. The reset email is the natural place to remind them.
- **Existing blank emails are allowed, not forced.** Forcing an email on next login would block members who just want to check an outing. A dismiss-free note on the list is enough; when someone without an email forgets their password, the reset page tells them to ask a friend or the site admin (admin can set a password).
- **Reset links use the request host, not `SITE_URL`.** `PasswordResetView` builds the link from `request` (`get_current_site` + `is_secure()`), which is validated by `ALLOWED_HOSTS`, so it's https automatically on PythonAnywhere. `SITE_URL` stays for notification emails sent outside a request (management commands).
- **24-hour expiry.** Django's default is 3 days; an emailed link that can take over an account should be short-lived. It's an env var for anyone who wants it different.
- **A readable console mailer for local dev.** With Django's console backend the long reset link is printed quoted-printable and wrapped with `=` soft breaks, so it can't be copied from the terminal. `ReadableConsoleEmailBackend` subclasses it and prints Subject/From/To and the decoded body. Django's `mail.E001` deploy check only knows its own dev backends, so `outings/mail.py` registers `outings.E001` (deploy-only) to keep `check --deploy` failing until SMTP is configured.
- **SMTP via environment variables.** The existing `DJANGO_EMAIL_*` block in `settings.py` (Django 6.1 `MAILERS`) already supported SMTP; it's now documented as required for password reset in production. No email service SDK, keeping `requirements.txt` at three packages.

## Local dev: how to try it

1. `..\Scripts\python.exe manage.py runserver`
2. Log in → **Forgot your password?** → enter an account's email.
3. The email prints in the runserver terminal; open the `http://127.0.0.1:8000/accounts/reset/…/` link, choose a new password, log in.

## Production checklist

```
DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
DJANGO_EMAIL_HOST=smtp.example.com
DJANGO_EMAIL_PORT=587
DJANGO_EMAIL_HOST_USER=…
DJANGO_EMAIL_HOST_PASSWORD=…        # never committed
DJANGO_EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=Our Little Circle <no-reply@your-domain>
```

`manage.py check --deploy` reports `outings.E001` until the backend is set.

## Verification

- `manage.py test`: **435 tests OK** (26 new in `test_password_reset.py`; registration POSTs in `test_flows.py`/`test_share_links.py` now include `email`). `check` clean, `makemigrations --check` no changes.
- `check --deploy` with the default mailer reports `outings.E001`.
- Browser (demo DB, 1280 and 390 px): register with email → log out → Forgot your password? → done page with the console hint → link printed on one line in the terminal → weak password rejected → new password saved → "Password changed" → log in with the new password → reusing the link shows "This link has expired". No console errors, no horizontal overflow.

## Not done (follow-ups)

- Verifying email ownership on signup or change (a confirmation link).
- Logging in with email as well as username.
- Rate-limiting reset requests per IP/address (needs a cache backend; PythonAnywhere's default local-memory cache is per process).
- HTML email alternative; the plain-text email is deliberate for now.
