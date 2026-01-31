import django.db.models.deletion
from django.db import migrations, models
from django.conf import settings


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0001_core"),
    ]

    operations = [
        migrations.CreateModel(
            name="EmailOTPCodes",
            fields=[
                ("otp_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("code_hash", models.CharField(max_length=128)),
                ("purpose", models.CharField(max_length=32)),
                ("expires_at", models.DateTimeField()),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("max_attempts", models.PositiveSmallIntegerField(default=5)),
                ("used", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "email_otp_codes",
            },
        ),
        migrations.CreateModel(
            name="LoginSessions",
            fields=[
                ("session_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("ip_address", models.CharField(blank=True, max_length=255, null=True)),
                (
                    "device_info",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                ("login_time", models.CharField(blank=True, max_length=255, null=True)),
                (
                    "logout_time",
                    models.CharField(blank=True, max_length=255, null=True),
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
                "db_table": "login_sessions",
            },
        ),
        migrations.CreateModel(
            name="PasswordResetRequests",
            fields=[
                ("reset_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("reset_token", models.CharField(max_length=255)),
                ("expires_at", models.CharField(max_length=255)),
                ("used", models.BooleanField(default=False)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "password_reset_requests",
            },
        ),
        migrations.CreateModel(
            name="RememberTokens",
            fields=[
                ("token_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("token_value", models.CharField(max_length=255)),
                ("expires_at", models.CharField(max_length=255)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "remember_tokens",
            },
        ),
        migrations.CreateModel(
            name="TwoFactorAuth",
            fields=[
                ("tfa_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("tfa_type", models.CharField(blank=True, max_length=255, null=True)),
                ("secret_key", models.CharField(blank=True, max_length=255, null=True)),
                ("is_enabled", models.BooleanField(default=False)),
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
                "db_table": "two_factor_auth",
            },
        ),
    ]
