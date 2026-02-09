import django.db.models.deletion
from django.db import migrations, models
from django.conf import settings


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0006_auth_ops"),
    ]

    operations = [
        migrations.CreateModel(
            name="ActivityLogs",
            fields=[
                ("log_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("action", models.CharField(max_length=255)),
                ("log_type", models.CharField(blank=True, max_length=50, null=True)),
                ("timestamp", models.CharField(max_length=255)),
                ("ip_address", models.CharField(blank=True, max_length=255, null=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "activity_logs",
            },
        ),
        migrations.CreateModel(
            name="Notifications",
            fields=[
                (
                    "notification_id",
                    models.IntegerField(primary_key=True, serialize=False),
                ),
                ("message", models.CharField(max_length=255)),
                ("status", models.CharField(blank=True, max_length=50, null=True)),
                ("created_at", models.CharField(max_length=255)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "notifications",
            },
        ),
    ]
