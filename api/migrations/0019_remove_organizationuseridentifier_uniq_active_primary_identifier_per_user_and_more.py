import api.models.organization_models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0018_organizationuseridentifier"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="organizationuseridentifier",
            name="uniq_active_primary_identifier_per_user",
        ),
        migrations.AlterField(
            model_name="organizations",
            name="logo",
            field=models.FileField(
                blank=True,
                null=True,
                upload_to=api.models.organization_models.organization_logo_upload_to,
            ),
        ),
        migrations.AddConstraint(
            model_name="organizationuseridentifier",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True), ("is_primary", True)),
                fields=("organization", "user"),
                name="uniq_active_primary_identifier_per_user",
            ),
        ),
    ]
