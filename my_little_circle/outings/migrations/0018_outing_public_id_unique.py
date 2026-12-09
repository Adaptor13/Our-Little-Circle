# Step 3 of 3: every row has a UUID now, so make it required and unique
# (unique also creates the index used by URL lookups).
import uuid

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("outings", "0017_outing_public_id_backfill"),
    ]

    operations = [
        migrations.AlterField(
            model_name="outing",
            name="public_id",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]
