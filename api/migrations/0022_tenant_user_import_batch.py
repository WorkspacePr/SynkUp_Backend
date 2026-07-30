import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0021_users_management_membership_identity"),
    ]

    operations = [
        migrations.CreateModel(
            name="TenantUserImportBatch",
            fields=[
                ("import_id", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("file_name", models.CharField(max_length=255)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("previewed", "Previewed"),
                            ("confirmed", "Confirmed"),
                            ("expired", "Expired"),
                        ],
                        default="previewed",
                        max_length=20,
                    ),
                ),
                ("preview_rows", models.JSONField(default=list)),
                ("valid_rows", models.JSONField(default=list)),
                ("result", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField()),
                ("confirmed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_user_import_batches",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="user_import_batches",
                        to="api.organizations",
                    ),
                ),
            ],
            options={
                "db_table": "tenant_user_import_batches",
                "ordering": ["-created_at"],
            },
        ),
    ]
