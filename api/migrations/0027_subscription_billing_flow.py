import uuid
from django.db import migrations, models
import django.db.models.deletion


def seed_catalog(apps, schema_editor):
    Plan = apps.get_model('api', 'Plan')
    definitions = [
        ('basic', '25000.00', '250000.00', 5, 50, {'attendance': True, 'reports': False}),
        ('pro', '75000.00', '750000.00', 25, 500, {'attendance': True, 'reports': True, 'advanced_admin': True}),
        ('enterprise', '200000.00', '2000000.00', 0, 0, {'attendance': True, 'reports': True, 'advanced_admin': True, 'priority_support': True}),
    ]
    for name, monthly, annual, units, users, entitlements in definitions:
        Plan.objects.update_or_create(plan=name, defaults={'feature_tier': name, 'amount_monthly': monthly, 'amount_yearly': annual, 'max_units_allowed': units, 'max_users_allowed': users, 'entitlements': entitlements, 'is_active': True})


class Migration(migrations.Migration):
    dependencies = [('api', '0026_report_generation_backend')]
    operations = [
        migrations.AddField(model_name='plan', name='entitlements', field=models.JSONField(blank=True, default=dict)),
        migrations.AddField(model_name='plan', name='feature_tier', field=models.CharField(default='basic', max_length=50)),
        migrations.AddField(model_name='organizationsubscription', name='billing_cycle', field=models.CharField(choices=[('monthly', 'Monthly'), ('annual', 'Annual')], default='monthly', max_length=20)),
        migrations.AddField(model_name='organizationsubscription', name='current_period_ends_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='organizationsubscription', name='expires_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='organizationsubscription', name='pending_billing_cycle', field=models.CharField(blank=True, choices=[('monthly', 'Monthly'), ('annual', 'Annual')], max_length=20, null=True)),
        migrations.AddField(model_name='organizationsubscription', name='pending_plan', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='pending_subscriptions', to='api.plan')),
        migrations.AddField(model_name='organizationsubscription', name='updated_at', field=models.DateTimeField(auto_now=True, null=True)),
        migrations.AlterField(model_name='organizationsubscription', name='status', field=models.CharField(choices=[('active', 'Active'), ('past_due', 'Past due'), ('expired', 'Expired'), ('cancelled', 'Cancelled'), ('trial', 'Trial')], default='trial', max_length=20)),
        migrations.CreateModel(name='BillingWebhookEvent', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')), ('provider', models.CharField(max_length=50)), ('provider_event_id', models.CharField(max_length=255)), ('event_type', models.CharField(max_length=100)), ('payload', models.JSONField(default=dict)), ('processed_at', models.DateTimeField(blank=True, null=True)), ('processing_error', models.TextField(blank=True)), ('created_at', models.DateTimeField(auto_now_add=True))], options={'db_table': 'billing_webhook_events'}),
        migrations.CreateModel(name='OrganizationPaymentMethod', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')), ('provider', models.CharField(default='mock', max_length=50)), ('provider_customer_ref', models.CharField(blank=True, max_length=255)), ('provider_payment_method_ref', models.CharField(max_length=255)), ('brand', models.CharField(blank=True, max_length=50)), ('last4', models.CharField(blank=True, max_length=4)), ('expiry_month', models.PositiveSmallIntegerField(blank=True, null=True)), ('expiry_year', models.PositiveSmallIntegerField(blank=True, null=True)), ('is_default', models.BooleanField(default=True)), ('updated_at', models.DateTimeField(auto_now=True)), ('created_at', models.DateTimeField(auto_now_add=True)), ('organization', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='payment_method', to='api.organizations'))], options={'db_table': 'organization_payment_methods'}),
        migrations.CreateModel(name='Invoice', fields=[('invoice_id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)), ('provider', models.CharField(default='mock', max_length=50)), ('provider_invoice_ref', models.CharField(max_length=255, unique=True)), ('number', models.CharField(blank=True, max_length=100)), ('status', models.CharField(choices=[('draft', 'Draft'), ('open', 'Open'), ('paid', 'Paid'), ('void', 'Void'), ('uncollectible', 'Uncollectible')], default='open', max_length=20)), ('currency', models.CharField(default='NGN', max_length=3)), ('amount_due', models.DecimalField(decimal_places=2, max_digits=12)), ('amount_paid', models.DecimalField(decimal_places=2, default=0, max_digits=12)), ('period_start', models.DateTimeField(blank=True, null=True)), ('period_end', models.DateTimeField(blank=True, null=True)), ('issued_at', models.DateTimeField()), ('paid_at', models.DateTimeField(blank=True, null=True)), ('provider_download_url', models.URLField(blank=True, max_length=1000)), ('provider_receipt_url', models.URLField(blank=True, max_length=1000)), ('created_at', models.DateTimeField(auto_now_add=True)), ('updated_at', models.DateTimeField(auto_now=True)), ('organization', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='invoices', to='api.organizations')), ('subscription', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='invoices', to='api.organizationsubscription'))], options={'db_table': 'subscription_invoices', 'ordering': ['-issued_at', '-created_at']}),
        migrations.AddConstraint(model_name='billingwebhookevent', constraint=models.UniqueConstraint(fields=('provider', 'provider_event_id'), name='uniq_billing_provider_event')),
        migrations.AddIndex(model_name='invoice', index=models.Index(fields=['organization', '-issued_at'], name='subscriptio_organiz_5acc76_idx')),
        migrations.RunPython(seed_catalog, migrations.RunPython.noop),
    ]
