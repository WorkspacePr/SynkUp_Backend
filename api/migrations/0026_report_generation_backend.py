from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('api', '0025_tenantloginchallenge')]
    operations = [
        migrations.AddField(model_name='reports', name='organization', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='generated_reports', to='api.organizations')),
        migrations.AddField(model_name='reports', name='name', field=models.CharField(default='Report', max_length=255)),
        migrations.AddField(model_name='reports', name='scope', field=models.CharField(default='organization', max_length=32)),
        migrations.AddField(model_name='reports', name='unit', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reports', to='api.unit')),
        migrations.AddField(model_name='reports', name='audience', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reports', to='api.organizationaudience')),
        migrations.AddField(model_name='reports', name='filters', field=models.JSONField(blank=True, default=dict)),
        migrations.AddField(model_name='reports', name='requested_format', field=models.CharField(default='csv', max_length=16)),
        migrations.AddField(model_name='reports', name='file_key', field=models.CharField(blank=True, max_length=512, null=True)),
        migrations.AddField(model_name='reports', name='file_name', field=models.CharField(blank=True, max_length=255, null=True)),
        migrations.AddField(model_name='reports', name='file_size', field=models.BigIntegerField(blank=True, null=True)),
        migrations.AddField(model_name='reports', name='content_type', field=models.CharField(blank=True, max_length=128, null=True)),
        migrations.AddField(model_name='reports', name='expires_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='reports', name='completed_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='reports', name='failure_code', field=models.CharField(blank=True, max_length=64, null=True)),
        migrations.AddField(model_name='reports', name='failure_detail', field=models.TextField(blank=True, null=True)),
        migrations.AddField(model_name='reports', name='idempotency_key', field=models.CharField(blank=True, max_length=128, null=True)),
        migrations.AddField(model_name='reports', name='updated_at', field=models.DateTimeField(auto_now=True, null=True)),
        migrations.CreateModel(name='ReportGenerationJob', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('status', models.CharField(default='queued', max_length=16)), ('attempts', models.PositiveIntegerField(default=0)),
            ('error_detail', models.TextField(blank=True, null=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('started_at', models.DateTimeField(blank=True, null=True)), ('finished_at', models.DateTimeField(blank=True, null=True)),
            ('report', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='generation_job', to='api.reports')),
        ], options={'db_table': 'report_generation_jobs'}),
        migrations.AddIndex(model_name='reports', index=models.Index(fields=['organization', 'status', 'created_at'], name='api_reports_org_status_created_idx')),
        migrations.AddIndex(model_name='reports', index=models.Index(fields=['organization', 'idempotency_key'], name='api_reports_org_idem_idx')),
    ]
