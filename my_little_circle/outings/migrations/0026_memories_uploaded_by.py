"""Who added each photo (the shared Memories album).

Until now only the organizer could upload gallery photos, so existing ones are
credited to the outing's owner. No photo or file is touched.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def credit_organizers(apps, schema_editor):
    Outing = apps.get_model("outings", "Outing")
    OutingImage = apps.get_model("outings", "OutingImage")
    owner = Outing.objects.filter(pk=OuterRef("outing_id")).values("owner_id")[:1]
    OutingImage.objects.filter(uploaded_by=None).update(uploaded_by=Subquery(owner))


class Migration(migrations.Migration):

    dependencies = [
        ("outings", "0025_backfill_notification_data"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="outingimage",
            name="uploaded_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="uploaded_memories",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(credit_organizers, migrations.RunPython.noop),
    ]
