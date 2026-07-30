from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0024_user_access_invitation_flow"),
    ]

    operations = [
        migrations.CreateModel(
            name="TenantLoginChallenge",
            fields=[
                ("tenant_login_challenge_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("challenge_id", models.CharField(max_length=128, unique=True)),
                ("email", models.EmailField(max_length=255)),
                ("remember", models.BooleanField(default=False)),
                ("otp_purpose", models.CharField(max_length=64)),
                ("expires_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("membership", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="api.organizationusers")),
                ("organization", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="api.organizations")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="api.users")),
            ],
            options={
                "db_table": "tenant_login_challenges",
            },
        ),
        migrations.AddIndex(
            model_name="tenantloginchallenge",
            index=models.Index(fields=["challenge_id"], name="api_tenantl_challen_6665be_idx"),
        ),
        migrations.AddIndex(
            model_name="tenantloginchallenge",
            index=models.Index(fields=["user", "organization"], name="api_tenantl_user_id_19f4b9_idx"),
        ),
        migrations.AddIndex(
            model_name="tenantloginchallenge",
            index=models.Index(fields=["expires_at"], name="api_tenantl_expires_0cdd93_idx"),
        ),
    ]
