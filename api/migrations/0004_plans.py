# import django.db.models.deletion

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0003_organizations"),
    ]

    operations = [
        migrations.CreateModel(
            name="Subscription",
            fields=[
                (
                    "plan",
                    models.CharField(max_length=100, primary_key=True, serialize=False),
                ),
                (
                    "amount_monthly",
                    models.DecimalField(
                        decimal_places=2,
                        help_text="Monthly subscription price",
                        max_digits=10,
                    ),
                ),
                (
                    "amount_yearly",
                    models.DecimalField(
                        decimal_places=2,
                        help_text="Yearly subscription price",
                        max_digits=10,
                    ),
                ),
                (
                    "organization_count",
                    models.IntegerField(
                        default=0,
                        help_text="Number of organizations subscribed to this plan",
                    ),
                ),
                (
                    "is_active",
                    models.BooleanField(
                        default=True,
                        help_text="Whether this plan is active/available for subscription",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Subscription Plan",
                "verbose_name_plural": "Subscription Plans",
                "db_table": "subscriptions",
                "ordering": ["plan"],
            },
        ),
    ]
