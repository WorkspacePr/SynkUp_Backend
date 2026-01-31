import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0004_plans"),
    ]

    operations = [
        migrations.CreateModel(
            name="OrganizationBillingStatistics",
            fields=[
                ("stat_id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "organizations_count",
                    models.IntegerField(
                        default=0,
                        help_text="Total number of organizations with billing records",
                    ),
                ),
                (
                    "active_subscriptions",
                    models.IntegerField(
                        default=0, help_text="Count of organizations with 'paid' status"
                    ),
                ),
                (
                    "overdue_billings",
                    models.IntegerField(
                        default=0,
                        help_text="Count of organizations with 'overdue' status",
                    ),
                ),
                (
                    "total_billed",
                    models.DecimalField(
                        decimal_places=2,
                        default=0,
                        help_text="Global total of all paid invoices",
                        max_digits=15,
                    ),
                ),
                (
                    "total_pending",
                    models.DecimalField(
                        decimal_places=2,
                        default=0,
                        help_text="Global total of pending payments",
                        max_digits=15,
                    ),
                ),
                (
                    "total_overdue",
                    models.DecimalField(
                        decimal_places=2,
                        default=0,
                        help_text="Global total of overdue payments",
                        max_digits=15,
                    ),
                ),
                (
                    "total_invoices",
                    models.IntegerField(
                        default=0, help_text="Total number of all invoices"
                    ),
                ),
                (
                    "paid_invoices",
                    models.IntegerField(
                        default=0, help_text="Total number of paid invoices"
                    ),
                ),
                (
                    "pending_invoices",
                    models.IntegerField(
                        default=0, help_text="Total number of pending invoices"
                    ),
                ),
                (
                    "overdue_invoices",
                    models.IntegerField(
                        default=0, help_text="Total number of overdue invoices"
                    ),
                ),
                (
                    "average_invoice_amount",
                    models.DecimalField(
                        decimal_places=2,
                        default=0,
                        help_text="Average amount across all invoices",
                        max_digits=10,
                    ),
                ),
                ("last_updated", models.DateTimeField(auto_now=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Organization Billing Statistics",
                "verbose_name_plural": "Organization Billing Statistics",
                "db_table": "organization_billing_statistics",
                "indexes": [
                    models.Index(
                        fields=["-last_updated"], name="organizatio_last_up_3adffb_idx"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="Billing",
            fields=[
                ("billing_id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "amount",
                    models.DecimalField(
                        blank=True, decimal_places=2, max_digits=10, null=True
                    ),
                ),
                (
                    "payment_status",
                    models.CharField(blank=True, max_length=50, null=True),
                ),
                (
                    "payment_method",
                    models.CharField(blank=True, max_length=50, null=True),
                ),
                (
                    "billing_date_dt",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                (
                    "last_payment_date",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                ("next_billing_date", models.DateField(blank=True, null=True)),
                (
                    "billing_cycle",
                    models.CharField(
                        choices=[("monthly", "Monthly"), ("yearly", "Yearly")],
                        default="monthly",
                        max_length=20,
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="api.organizations",
                    ),
                ),
                (
                    "plan",
                    models.ForeignKey(
                        help_text="Subscription plan for this billing",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="billings",
                        to="api.subscription",
                    ),
                ),
            ],
            options={
                "db_table": "billing",
                "indexes": [
                    models.Index(
                        fields=["payment_status"], name="billing_payment_7dc19d_idx"
                    ),
                    models.Index(
                        fields=["organization", "-billing_date_dt"],
                        name="billing_organiz_63bb9d_idx",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="BillingHistory",
            fields=[
                ("history_id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "total_paid",
                    models.DecimalField(decimal_places=2, default=0, max_digits=15),
                ),
                ("active_subscriptions", models.IntegerField(default=0)),
                ("overdue_count", models.IntegerField(default=0)),
                ("pending_count", models.IntegerField(default=0)),
                ("snapshot_date", models.DateField()),
                (
                    "snapshot_type",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                        ],
                        default="daily",
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="api.organizations",
                    ),
                ),
            ],
            options={
                "db_table": "billing_history",
                "indexes": [
                    models.Index(
                        fields=["snapshot_date", "snapshot_type"],
                        name="billing_his_snapsho_cd76a2_idx",
                    ),
                    models.Index(
                        fields=["organization", "-snapshot_date"],
                        name="billing_his_organiz_7f5c6f_idx",
                    ),
                ],
                "unique_together": {("organization", "snapshot_date", "snapshot_type")},
            },
        ),
    ]
