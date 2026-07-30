import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0023_users_password_changed_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="organizationusers",
            name="access_status",
            field=models.CharField(
                choices=[
                    ("no_email", "No email"),
                    ("pending_invitation", "Pending invitation"),
                    ("pending_setup", "Pending account setup"),
                    ("active", "Active"),
                    ("invitation_expired", "Invitation expired"),
                    ("invitation_revoked", "Invitation revoked"),
                    ("disabled", "Disabled"),
                ],
                default="active",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="invitations",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("membership", "Membership"),
                    ("user_access", "Provisioned user access"),
                ],
                default="membership",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="invitations",
            name="provisioned_membership",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="access_invitations",
                to="api.organizationusers",
            ),
        ),
        migrations.AddField(
            model_name="invitations",
            name="sent_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="invitations",
            name="delivery_status",
            field=models.CharField(blank=True, max_length=32, null=True),
        ),
        migrations.AddField(
            model_name="invitations",
            name="delivery_error",
            field=models.TextField(blank=True, null=True),
        ),
    ]
