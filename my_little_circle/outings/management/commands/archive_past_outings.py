"""Archive outings that ended a while ago.

    python manage.py archive_past_outings [--days 30] [--dry-run]

Archived outings disappear from the default list and the map, and become
read-only for planning. Organizers can unarchive them from the outing page.
"""

from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from outings.models import Outing


class Command(BaseCommand):
    help = "Archive outings whose last day was more than --days days ago."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30, help="Grace period (default 30).")
        parser.add_argument("--dry-run", action="store_true", help="List, don't archive.")

    def handle(self, *args, days=30, dry_run=False, **options):
        cutoff = date.today() - timedelta(days=max(days, 0))
        outings = Outing.objects.active().past(today=cutoff)
        if dry_run:
            for outing in outings.order_by("proposed_date"):
                self.stdout.write(f"Would archive: {outing.title} (#{outing.pk})")
            count = outings.count()
        else:
            count = outings.update(archived_at=timezone.now())
        verb = "would archive" if dry_run else "archived"
        self.stdout.write(self.style.SUCCESS(f"Done. {verb}: {count}."))
