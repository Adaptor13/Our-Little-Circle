# Stored notification links point at integer outing URLs ("/12/#activities",
# "/outings/12/requests/"), which stop resolving once URLs use public_id.
# Rewrite the outing segment to the outing's UUID (and back on reverse).
import re

from django.db import migrations


def _rewrite(apps, to_uuid):
    Notification = apps.get_model("outings", "Notification")
    changed = []
    rows = (
        Notification.objects.filter(outing__isnull=False)
        .exclude(url="")
        .select_related("outing")
        .only("pk", "url", "outing__id", "outing__public_id")
    )
    for notification in rows.iterator():
        outing = notification.outing
        old, new = (
            (str(outing.pk), str(outing.public_id))
            if to_uuid
            else (str(outing.public_id), str(outing.pk))
        )
        pattern = re.compile(rf"^/(outings/)?{re.escape(old)}(?=[/#?]|$)")
        url, count = pattern.subn(lambda m: f"/{m.group(1) or ''}{new}", notification.url)
        if count:
            notification.url = url
            changed.append(notification)
    Notification.objects.bulk_update(changed, ["url"], batch_size=500)


def forwards(apps, schema_editor):
    _rewrite(apps, to_uuid=True)


def backwards(apps, schema_editor):
    _rewrite(apps, to_uuid=False)


class Migration(migrations.Migration):

    dependencies = [
        ("outings", "0018_outing_public_id_unique"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
