from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('api', '0027_subscription_billing_flow')]
    operations = [
        migrations.CreateModel(
            name='PendingEmailChange',
            fields=[
                ('email_change_id', models.BigAutoField(primary_key=True, serialize=False)),
                ('old_email', models.EmailField(max_length=255)), ('new_email', models.EmailField(max_length=255)),
                ('token_hash', models.CharField(max_length=128)), ('expires_at', models.DateTimeField()),
                ('used_at', models.DateTimeField(blank=True, null=True)), ('cancelled_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('organization', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='api.organizations')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='pending_email_changes', to='api.users')),
            ], options={'db_table': 'pending_email_changes'},
        ),
        migrations.AddIndex(model_name='pendingemailchange', index=models.Index(fields=['user', 'organization'], name='pending_ema_user_id_210bae_idx')),
        migrations.AddIndex(model_name='pendingemailchange', index=models.Index(fields=['expires_at'], name='pending_ema_expires_e50f5c_idx')),
    ]
