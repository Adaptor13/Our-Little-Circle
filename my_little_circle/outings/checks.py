"""Deployment checks for production settings (run by `manage.py check --deploy`).

Each one catches a misconfiguration that would otherwise only show up on the
live site: a password reset email that never arrives, a reset link that
points at localhost, or a form that fails with "CSRF verification failed".
"""

from urllib.parse import urlsplit

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

from .mail import BREVO_BACKEND, CONSOLE_BACKENDS, default_backend

LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1", "testserver"}
PLACEHOLDER_SENDERS = {"", "webmaster@localhost", "root@localhost"}


def _mailer_options():
    return getattr(settings, "MAILERS", {}).get("default", {}).get("OPTIONS", {})


@register(Tags.mail, deploy=True)
def check_email_delivery(app_configs, **kwargs):
    backend = default_backend()
    problems = []
    if backend == BREVO_BACKEND and not _mailer_options().get("api_key"):
        problems.append(Error(
            "DJANGO_EMAIL_BACKEND is brevo but BREVO_API_KEY is empty, so no email can be sent.",
            hint="Create an API key in Brevo (SMTP & API > API keys) and set BREVO_API_KEY in .env.",
            id="outings.E002",
        ))
    if backend == "django.core.mail.backends.smtp.EmailBackend":
        options = _mailer_options()
        if options.get("host") in ("", "localhost") or not options.get("username"):
            problems.append(Warning(
                "The SMTP mailer has no DJANGO_EMAIL_HOST or DJANGO_EMAIL_HOST_USER, so "
                "password reset emails will probably fail.",
                hint="Set the DJANGO_EMAIL_HOST* variables, or use DJANGO_EMAIL_BACKEND=brevo "
                "on PythonAnywhere's free tier.",
                id="outings.W004",
            ))
    if backend not in CONSOLE_BACKENDS:
        sender = (settings.DEFAULT_FROM_EMAIL or "").strip().lower()
        if sender in PLACEHOLDER_SENDERS or sender.endswith("@localhost") or sender.endswith("@localhost>"):
            problems.append(Warning(
                f"DEFAULT_FROM_EMAIL is {settings.DEFAULT_FROM_EMAIL!r}; mail providers reject it.",
                hint='Set DEFAULT_FROM_EMAIL to a sender you verified, e.g. "Our Little Circle <you@example.com>".',
                id="outings.W001",
            ))
    return problems


@register(Tags.security, deploy=True)
def check_public_urls(app_configs, **kwargs):
    problems = []
    site = urlsplit(getattr(settings, "SITE_URL", "") or "")
    if site.scheme != "https" or (site.hostname or "") in LOCAL_HOSTS:
        problems.append(Warning(
            f"SITE_URL is {settings.SITE_URL!r}; links in notification emails need the public https address.",
            hint="Set SITE_URL=https://<username>.pythonanywhere.com",
            id="outings.W002",
        ))
    trusted = {origin.rstrip("/").lower() for origin in settings.CSRF_TRUSTED_ORIGINS}
    for host in settings.ALLOWED_HOSTS:
        host = host.strip().lower()
        if not host or host in LOCAL_HOSTS or "*" in host or host.startswith("."):
            continue
        if f"https://{host}" not in trusted:
            problems.append(Warning(
                f"ALLOWED_HOSTS has {host!r} but CSRF_TRUSTED_ORIGINS lacks 'https://{host}'.",
                hint="Add it to DJANGO_CSRF_TRUSTED_ORIGINS so logins and forms work behind "
                "PythonAnywhere's HTTPS proxy.",
                id="outings.W003",
            ))
    return problems
