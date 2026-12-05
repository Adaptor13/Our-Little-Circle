"""Recompute stored coordinates / resolved short links for existing outings.

    python manage.py sync_outing_locations                       # offline only
    python manage.py sync_outing_locations --resolve-short-links # also follow maps.app.goo.gl
    python manage.py sync_outing_locations --geocode             # also look up place names

Already-geocoded outings are left alone (their place text has no coordinates
of its own, so an offline pass would otherwise wipe them). Geocoding pauses a
second between lookups, as Nominatim's usage policy asks.
"""

import time
from collections import Counter

from django.core.management.base import BaseCommand

from outings.geocoding import geocoding_enabled
from outings.models import Outing


class Command(BaseCommand):
    help = "Recompute latitude/longitude (and optionally resolve short map links) for outings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--resolve-short-links",
            action="store_true",
            help="Follow maps.app.goo.gl / goo.gl/maps links (network, allow-listed hosts only).",
        )
        parser.add_argument(
            "--geocode",
            action="store_true",
            help="Look up plain place names without coordinates (needs GEOCODING_ENABLED).",
        )

    def handle(self, *args, resolve_short_links=False, geocode=False, **options):
        if geocode and not geocoding_enabled():
            self.stderr.write("--geocode ignored: set GEOCODING_ENABLED=True to allow lookups.")
            geocode = False
        fields = ["resolved_location_url", "latitude", "longitude", "coordinates_source"]
        counts = Counter()
        for outing in Outing.objects.exclude(location=""):
            if outing.coordinates_source == Outing.COORDS_GEOCODED:
                counts["kept geocoded"] += 1
                continue
            before = tuple(getattr(outing, field) for field in fields)
            status = outing.sync_location_data(
                resolve_short_links=resolve_short_links, use_geocoding=geocode
            )
            counts[status] += 1
            if status in ("geocoded", "not_found"):
                time.sleep(1)
            after = tuple(getattr(outing, field) for field in fields)
            if after != before:
                outing.save(update_fields=fields)
                counts["updated"] += 1
        summary = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items()))
        self.stdout.write(self.style.SUCCESS(f"Done. {summary or 'no outings with a location'}"))
