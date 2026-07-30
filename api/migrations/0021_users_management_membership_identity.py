from django.db import migrations, models
from django.db.models import Q


def populate_membership_identity(apps, schema_editor):
    OrganizationUsers = apps.get_model("api", "OrganizationUsers")
    for membership in OrganizationUsers.objects.select_related("user").iterator():
        user = membership.user
        full_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
        membership.display_name = full_name or user.username
        membership.contact_email = user.email
        membership.save(update_fields=["display_name", "contact_email"])


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0020_unit_management_contract"),
    ]

    operations = [
        migrations.AddField(
            model_name="organizationusers",
            name="display_name",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="organizationusers",
            name="contact_email",
            field=models.EmailField(blank=True, max_length=254, null=True),
        ),
        migrations.RunPython(populate_membership_identity, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="organizationusers",
            constraint=models.UniqueConstraint(
                condition=Q(contact_email__isnull=False),
                fields=("organization", "contact_email"),
                name="uniq_org_membership_contact_email",
            ),
        ),
    ]
