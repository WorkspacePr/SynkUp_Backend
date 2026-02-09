import django.db.models.deletion
from django.db import migrations, models
from django.conf import settings


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0001_core"),
    ]

    operations = [
        migrations.CreateModel(
            name="Settings",
            fields=[
                ("setting_id", models.IntegerField(primary_key=True, serialize=False)),
                ("key", models.CharField(max_length=255)),
                ("value", models.CharField(max_length=255)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "settings",
                "unique_together": {("user", "key")},
            },
        ),
    ]
