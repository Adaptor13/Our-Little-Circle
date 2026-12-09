"""Send one test email through the configured mailer and report the result.

The password reset page never says whether sending worked (so it can't reveal
which addresses have accounts), and Django only logs the failure. Run this on
the server after changing email settings:

    python manage.py send_test_email you@example.com
"""

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

from outings.mail import CONSOLE_BACKENDS, default_backend


class Command(BaseCommand):
    help = "Send a test email through the configured mailer (DJANGO_EMAIL_BACKEND)."

    def add_arguments(self, parser):
        parser.add_argument("recipient", help="Address to send the test email to.")

    def handle(self, *args, recipient, **options):
        backend = default_backend()
        self.stdout.write(f"Mailer: {backend}")
        self.stdout.write(f"From:   {settings.DEFAULT_FROM_EMAIL}")
        if backend in CONSOLE_BACKENDS:
            self.stdout.write(self.style.WARNING(
                "The console mailer only prints emails here; nothing is delivered. "
                "Set DJANGO_EMAIL_BACKEND=smtp or brevo in .env."
            ))
        try:
            sent = send_mail(
                "Our Little Circle test email",
                "This is a test from Our Little Circle. If you can read it, "
                "password reset emails will arrive too.",
                None,
                [recipient],
            )
        except Exception as error:  # noqa: BLE001 - report any mailer failure plainly
            raise CommandError(
                f"Sending failed: {type(error).__name__}: {error}\n"
                "On PythonAnywhere's free tier SMTP is blocked: use DJANGO_EMAIL_BACKEND=brevo "
                "(see docs/2026-12-09-pythonanywhere-deployment-update.md)."
            ) from None
        if not sent:
            raise CommandError("The mailer accepted no messages.")
        self.stdout.write(self.style.SUCCESS(f"Sent a test email to {recipient}."))
