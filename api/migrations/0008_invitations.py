import django.db.models.deletion
from django.db import migrations, models
from django.conf import settings


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0003_organizations"),
    ]

    operations = [
        migrations.CreateModel(
            name="Invitations",
            fields=[
                ("invite_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("invited_email", models.CharField(max_length=255)),
                ("status", models.CharField(max_length=255)),
                ("created_at", models.CharField(max_length=255)),
                (
                    "invited_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="api.organizations",
                    ),
                ),
            ],
            options={
                "db_table": "invitations",
            },
        ),
    ]
