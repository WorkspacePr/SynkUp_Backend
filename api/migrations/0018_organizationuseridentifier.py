import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0017_seed_free_trial_plan"),
    ]

    operations = [
        migrations.CreateModel(
            name="OrganizationUserIdentifier",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("identifier_type", models.CharField(max_length=100)),
                ("identifier_value", models.CharField(max_length=255)),
                ("is_primary", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("organization", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="user_identifiers", to="api.organizations")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="organization_identifiers", to="api.users")),
            ],
            options={
                "db_table": "organization_user_identifiers",
            },
        ),
        migrations.AddConstraint(
            model_name="organizationuseridentifier",
            constraint=models.UniqueConstraint(
                condition=Q(("is_active", True)),
                fields=("organization", "identifier_value"),
                name="uniq_active_org_identifier_value",
            ),
        ),
        migrations.AddConstraint(
            model_name="organizationuseridentifier",
            constraint=models.UniqueConstraint(
                condition=Q(("is_primary", True), ("is_active", True)),
                fields=("organization", "user"),
                name="uniq_active_primary_identifier_per_user",
            ),
        ),
    ]
