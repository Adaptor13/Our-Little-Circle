"""Create missing gallery thumbnails (for photos uploaded before thumbnails).

    python manage.py generate_thumbnails [--all]
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from outings.models import OutingImage


class Command(BaseCommand):
    help = "Generate thumbnails for gallery photos that don't have one."

    def add_arguments(self, parser):
        parser.add_argument(
            "--all", action="store_true", help="Regenerate every thumbnail, not just missing ones."
        )

    def handle(self, *args, all=False, **options):
        photos = OutingImage.objects.exclude(image="")
        if not all:
            photos = photos.filter(thumbnail="")
        made = failed = 0
        for photo in photos.iterator():
            old = photo.thumbnail.name if photo.thumbnail else ""
            old_storage = photo.thumbnail.storage
            if photo.generate_thumbnail():
                made += 1
                if old and old != photo.thumbnail.name:
                    transaction.on_commit(lambda n=old, s=old_storage: s.delete(n))
            else:
                failed += 1
        self.stdout.write(self.style.SUCCESS(f"Done. Thumbnails made: {made}, failed: {failed}."))
