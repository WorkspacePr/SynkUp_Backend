from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0014_make_audience_setup_required"),
    ]

    operations = [
        migrations.CreateModel(
            name="OrganizationRegistrationVerification",
            fields=[
                ("verification_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("email", models.EmailField(max_length=255)),
                ("organization_name", models.CharField(max_length=255)),
                ("subdomain", models.CharField(max_length=255)),
                ("code_hash", models.CharField(max_length=128)),
                ("code_expires_at", models.DateTimeField()),
                ("code_used", models.BooleanField(default=False)),
                ("code_verified_at", models.DateTimeField(blank=True, null=True)),
                ("verification_token_hash", models.CharField(blank=True, max_length=128, null=True)),
                ("verification_token_expires_at", models.DateTimeField(blank=True, null=True)),
                ("token_used", models.BooleanField(default=False)),
                ("token_used_at", models.DateTimeField(blank=True, null=True)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("max_attempts", models.PositiveSmallIntegerField(default=5)),
                ("last_sent_at", models.DateTimeField(auto_now_add=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "organization_registration_verifications",
            },
        ),
        migrations.AddIndex(
            model_name="organizationregistrationverification",
            index=models.Index(fields=["email", "created_at"], name="organizatio_email_102f61_idx"),
        ),
        migrations.AddIndex(
            model_name="organizationregistrationverification",
            index=models.Index(fields=["subdomain", "created_at"], name="organizatio_subdoma_a602c2_idx"),
        ),
    ]
