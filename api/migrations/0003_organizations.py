import django.db.models.deletion

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0002_modules_and_system"),
    ]

    operations = [
        migrations.CreateModel(
            name="Organizations",
            fields=[
                (
                    "organization_id",
                    models.BigAutoField(primary_key=True, serialize=False),
                ),
                ("name", models.CharField(max_length=255)),
                ("email", models.CharField(blank=True, max_length=255, null=True)),
                ("phone", models.CharField(blank=True, max_length=255, null=True)),
                ("address", models.CharField(blank=True, max_length=255, null=True)),
                (
                    "industry_type",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                ("created_at", models.CharField(max_length=255)),
                ("updated_at", models.CharField(blank=True, max_length=255, null=True)),
            ],
            options={
                "db_table": "organizations",
            },
        ),
        migrations.CreateModel(
            name="OrganizationUsers",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "role_in_org",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="api.organizations",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "organization_users",
                "unique_together": {("organization", "user")},
            },
        ),
        migrations.CreateModel(
            name="Departments",
            fields=[
                (
                    "department_id",
                    models.BigAutoField(primary_key=True, serialize=False),
                ),
                ("department_name", models.CharField(max_length=255)),
                (
                    "description",
                    models.CharField(blank=True, max_length=255, null=True),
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
                "db_table": "departments",
            },
        ),
        migrations.CreateModel(
            name="Teams",
            fields=[
                ("team_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("team_name", models.CharField(max_length=255)),
                (
                    "description",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                (
                    "department",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="api.departments",
                    ),
                ),
            ],
            options={
                "db_table": "teams",
            },
        ),
        migrations.CreateModel(
            name="OrganizationModules",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("is_enabled", models.BooleanField(default=True)),
                ("config_json", models.JSONField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "module",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, to="api.modules"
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
                "db_table": "organization_modules",
                "unique_together": {("organization", "module")},
            },
        ),
        migrations.CreateModel(
            name="OrganizationConfigurations",
            fields=[
                ("config_id", models.IntegerField(primary_key=True, serialize=False)),
                ("key", models.CharField(max_length=255)),
                ("value", models.TextField()),
                ("description", models.TextField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="api.organizations",
                    ),
                ),
            ],
            options={
                "db_table": "organization_configurations",
                "unique_together": {("organization", "key")},
            },
        ),
    ]
