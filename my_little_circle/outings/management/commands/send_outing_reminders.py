"""Send due outing reminders as notifications (and opt-in emails).

Run it every few minutes from cron or Windows Task Scheduler:

    python manage.py send_outing_reminders [--dry-run]

An outing's reminder is due once ``starts_at - reminder`` has passed and the
outing hasn't started yet. Each reminder is sent once (``reminder_sent_at``);
editing the date, start time or reminder resets it.
"""

from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from outings.models import Notification, Outing
from outings.notifications import notify

# The longest reminder is a week, so nothing further out can be due.
LOOKAHEAD = timedelta(days=8)


class Command(BaseCommand):
    help = "Send reminders for outings whose reminder time has arrived."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List, don't send.")

    def handle(self, *args, dry_run=False, **options):
        now = timezone.now()
        today = date.today()
        candidates = (
            Outing.objects.active()
            .exclude(status=Outing.COMPLETED)
            .filter(
                reminder_minutes__isnull=False,
                reminder_sent_at__isnull=True,
                proposed_date__gte=today - timedelta(days=1),
                proposed_date__lte=today + LOOKAHEAD,
            )
            .select_related("owner")
        )
        sent = 0
        for outing in candidates:
            if not outing.reminder_due(now):
                continue
            sent += 1
            if dry_run:
                self.stdout.write(f"Would remind: {outing.title} (#{outing.pk})")
                continue
            when = date_format(timezone.localtime(outing.starts_at), "D j M")
            if outing.start_time:
                when += f" at {outing.start_time.strftime('%H:%M')}"
            with transaction.atomic():
                notify(
                    outing.participants(),
                    Notification.REMINDER,
                    f"Reminder: {outing.title} is on {when}.",
                    outing=outing,
                    url=reverse("outing_detail", args=[outing.pk]),
                )
                outing.reminder_sent_at = now
                outing.save(update_fields=["reminder_sent_at"])
        verb = "would send" if dry_run else "sent"
        self.stdout.write(self.style.SUCCESS(f"Done. Reminders {verb}: {sent}."))
