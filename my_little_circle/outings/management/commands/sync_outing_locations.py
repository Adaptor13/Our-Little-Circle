"""Recompute stored coordinates / resolved short links for existing outings.

    python manage.py sync_outing_locations                       # offline only
    python manage.py sync_outing_locations --resolve-short-links # also follow maps.app.goo.gl
"""

from collections import Counter

from django.core.management.base import BaseCommand

from outings.models import Outing


class Command(BaseCommand):
    help = "Recompute latitude/longitude (and optionally resolve short map links) for outings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--resolve-short-links",
            action="store_true",
            help="Follow maps.app.goo.gl / goo.gl/maps links (network, allow-listed hosts only).",
        )

    def handle(self, *args, resolve_short_links=False, **options):
        counts = Counter()
        for outing in Outing.objects.exclude(location=""):
            before = (outing.resolved_location_url, outing.latitude, outing.longitude)
            status = outing.sync_location_data(resolve_short_links=resolve_short_links)
            counts[status] += 1
            after = (outing.resolved_location_url, outing.latitude, outing.longitude)
            if after != before:
                outing.save(update_fields=["resolved_location_url", "latitude", "longitude"])
                counts["updated"] += 1
        summary = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items()))
        self.stdout.write(self.style.SUCCESS(f"Done. {summary or 'no outings with a location'}"))
