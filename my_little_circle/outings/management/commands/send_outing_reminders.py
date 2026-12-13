"""Send due outing reminders as notifications (and opt-in emails).

Run it every few minutes from cron or Windows Task Scheduler:

    python manage.py send_outing_reminders [--dry-run]

An outing's reminder is due once ``starts_at - reminder`` has passed and the
outing hasn't started yet. Each reminder is sent once (``reminder_sent_at``);
editing the date, start time or reminder resets it.

It also sends "RSVPs close tomorrow" for open public outings whose
``rsvp_deadline`` is tomorrow: to the organizer (with the number of requests
waiting) and to everyone going (so they can share the link in time). Sent once
per deadline (``rsvp_reminder_sent_at``, reset when the deadline changes).
"""

from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from outings.models import JoinRequest, Notification, Outing
from outings.notifications import Day, notice, notice_plural, notify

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
            day = Day(outing.proposed_date, "D j M")
            if outing.start_time:
                text = notice(
                    "Reminder: %(outing)s is on %(day)s at %(time)s.",
                    outing=outing.title, day=day, time=outing.start_time.strftime("%H:%M"),
                )
            else:
                text = notice("Reminder: %(outing)s is on %(day)s.", outing=outing.title, day=day)
            with transaction.atomic():
                notify(
                    outing.participants(),
                    Notification.REMINDER,
                    text,
                    outing=outing,
                    url=outing.get_absolute_url(),
                )
                outing.reminder_sent_at = now
                outing.save(update_fields=["reminder_sent_at"])
        rsvp_sent = self.send_rsvp_closing(now, today, dry_run)
        verb = "would send" if dry_run else "sent"
        self.stdout.write(
            self.style.SUCCESS(f"Done. Reminders {verb}: {sent}. RSVP notices {verb}: {rsvp_sent}.")
        )

    def send_rsvp_closing(self, now, today, dry_run):
        """Notify about public outings whose RSVPs close tomorrow (once each)."""
        tomorrow = today + timedelta(days=1)
        candidates = (
            Outing.objects.active()
            .exclude(status=Outing.COMPLETED)
            .filter(
                visibility=Outing.PUBLIC,
                rsvp_deadline=tomorrow,
                rsvp_reminder_sent_at__isnull=True,
            )
            .select_related("owner")
        )
        sent = 0
        for outing in candidates:
            sent += 1
            if dry_run:
                self.stdout.write(f"Would send RSVP notice: {outing.title} (#{outing.pk})")
                continue
            day = Day(outing.rsvp_deadline, "D j M")
            pending = outing.join_requests.filter(status=JoinRequest.PENDING).count()
            if pending:
                owner_text = notice_plural(
                    "RSVPs for %(outing)s close tomorrow (%(day)s). %(n)s join request waiting for you.",
                    "RSVPs for %(outing)s close tomorrow (%(day)s). %(n)s join requests waiting for you.",
                    pending, outing=outing.title, day=day,
                )
            else:
                owner_text = notice(
                    "RSVPs for %(outing)s close tomorrow (%(day)s).", outing=outing.title, day=day
                )
            with transaction.atomic():
                notify(
                    [outing.owner],
                    Notification.RSVP_CLOSING,
                    owner_text,
                    outing=outing,
                    url=outing.get_absolute_url(),
                )
                notify(
                    [p for p in outing.participants() if p.pk != outing.owner_id],
                    Notification.RSVP_CLOSING,
                    notice(
                        "RSVPs for %(outing)s close tomorrow (%(day)s). "
                        "Share the link if anyone else wants to come.",
                        outing=outing.title, day=day,
                    ),
                    outing=outing,
                    url=outing.get_absolute_url(),
                )
                outing.rsvp_reminder_sent_at = now
                outing.save(update_fields=["rsvp_reminder_sent_at"])
        return sent
