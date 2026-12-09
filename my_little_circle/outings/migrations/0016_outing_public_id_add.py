# Step 1 of 3 for Outing.public_id (Django's recipe for adding a unique field
# to a table with existing rows). Added as nullable with no default: a callable
# default would be evaluated once and give every existing row the same UUID.
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("outings", "0015_create_missing_profiles"),
    ]

    operations = [
        migrations.AddField(
            model_name="outing",
            name="public_id",
            field=models.UUIDField(editable=False, null=True),
        ),
    ]
