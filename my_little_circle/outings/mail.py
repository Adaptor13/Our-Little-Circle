"""Local-dev email: print messages readably in the runserver terminal.

Django's console backend prints the raw MIME message. Long lines (such as a
password reset link) come out quoted-printable, wrapped with ``=`` soft line
breaks, so the link can't be copied. This backend prints the key headers and
the *decoded* text body instead. It is development-only: ``check --deploy``
reports ``outings.E001`` while it is the default mailer, just as Django's own
mail.E001 does for the stock console backend.

Production has two choices (see docs/2026-12-09-pythonanywhere-deployment-update.md):

* ``django.core.mail.backends.smtp.EmailBackend``: any SMTP server. Needs
  outbound SMTP, which PythonAnywhere's free tier does not offer.
* ``BrevoEmailBackend`` below: Brevo's transactional email API over HTTPS
  (``api.brevo.com`` is on PythonAnywhere's free-account allowlist). Plain
  ``urllib``, so no new dependency.
"""

import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.checks import Error, Tags, register
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.console import EmailBackend as DjangoConsoleBackend

logger = logging.getLogger(__name__)

READABLE_CONSOLE_BACKEND = "outings.mail.ReadableConsoleEmailBackend"
BREVO_BACKEND = "outings.mail.BrevoEmailBackend"
BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
CONSOLE_BACKENDS = {
    READABLE_CONSOLE_BACKEND,
    "django.core.mail.backends.console.EmailBackend",
}


class ReadableConsoleEmailBackend(DjangoConsoleBackend):
    def write_message(self, message):
        lines = [
            f"Subject: {message.subject}",
            f"From: {message.from_email}",
            f"To: {', '.join(message.to)}",
            "",
            message.body.rstrip(),
            "",
        ]
        self.stream.write("\n".join(lines) + "\n")
        self.stream.write("-" * 79 + "\n")


class EmailDeliveryError(Exception):
    """The email API refused or couldn't be reached. Never includes the key."""


def _post_json(url, payload, headers, timeout):
    """POST JSON over HTTPS and return the decoded response (tests patch this)."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (fixed https URL)
            body = response.read(65536)
    except urllib.error.HTTPError as error:
        detail = error.read(500).decode("utf-8", "replace")
        raise EmailDeliveryError(f"Email API returned HTTP {error.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise EmailDeliveryError(f"Couldn't reach the email API: {error}") from None
    return json.loads(body or b"{}")


def _address(value):
    name, email = parseaddr(value)
    return {"email": email, "name": name} if name else {"email": email}


class BrevoEmailBackend(BaseEmailBackend):
    """Send through Brevo's transactional API (https://api.brevo.com).

    MAILERS["default"]["OPTIONS"]: ``api_key`` (from BREVO_API_KEY) and
    ``timeout`` in seconds. The sender (DEFAULT_FROM_EMAIL) must be a sender
    or domain verified in the Brevo dashboard, or Brevo rejects the message.
    """

    def __init__(self, api_key="", timeout=10, fail_silently=False, **kwargs):
        super().__init__(**kwargs)
        self.api_key = api_key
        self.timeout = timeout
        self.fail_silently = fail_silently

    def payload(self, message):
        data = {
            "sender": _address(message.from_email or settings.DEFAULT_FROM_EMAIL),
            "to": [_address(a) for a in message.to],
            "subject": message.subject,
            "textContent": message.body,
        }
        if message.cc:
            data["cc"] = [_address(a) for a in message.cc]
        if message.bcc:
            data["bcc"] = [_address(a) for a in message.bcc]
        if message.reply_to:
            data["replyTo"] = _address(message.reply_to[0])
        for content, mimetype in getattr(message, "alternatives", []) or []:
            if mimetype == "text/html":
                data["htmlContent"] = content
        if not data["to"]:  # Only cc/bcc: Brevo needs at least one "to".
            moved = "cc" if message.cc else "bcc"
            data["to"] = data.pop(moved)
        return data

    def send_messages(self, email_messages):
        if not email_messages:
            return 0
        if not self.api_key:
            if self.fail_silently:
                return 0
            raise EmailDeliveryError("BREVO_API_KEY is not set.")
        sent = 0
        for message in email_messages:
            if not message.recipients():
                continue
            try:
                _post_json(BREVO_API_URL, self.payload(message), {"api-key": self.api_key}, self.timeout)
            except EmailDeliveryError:
                if not self.fail_silently:
                    raise
                logger.exception("Brevo couldn't send an email")
                continue
            sent += 1
        return sent


def default_backend():
    return getattr(settings, "MAILERS", {}).get("default", {}).get("BACKEND", "")


def emails_print_to_console():
    """True when mail goes to the terminal (the local-dev default)."""
    return default_backend() in CONSOLE_BACKENDS


@register(Tags.mail, deploy=True)
def check_readable_console_backend(app_configs, **kwargs):
    if default_backend() != READABLE_CONSOLE_BACKEND:
        return []
    return [
        Error(
            "The default mailer prints emails to the console, so password reset "
            "and notification emails are never delivered.",
            hint="Set DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend "
            "and the DJANGO_EMAIL_HOST* variables.",
            id="outings.E001",
        )
    ]
