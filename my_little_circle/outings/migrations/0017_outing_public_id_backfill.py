# Step 2 of 3: give every existing outing its own random UUID.
import uuid

from django.db import migrations


def backfill_public_ids(apps, schema_editor):
    Outing = apps.get_model("outings", "Outing")
    pending = []
    for outing in Outing.objects.filter(public_id__isnull=True).only("pk").iterator():
        outing.public_id = uuid.uuid4()
        pending.append(outing)
    Outing.objects.bulk_update(pending, ["public_id"], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ("outings", "0016_outing_public_id_add"),
    ]

    operations = [
        migrations.RunPython(backfill_public_ids, migrations.RunPython.noop),
    ]
