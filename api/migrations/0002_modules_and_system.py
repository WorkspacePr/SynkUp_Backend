from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0001_core"),
    ]

    operations = [
        migrations.CreateModel(
            name="Modules",
            fields=[
                ("module_id", models.IntegerField(primary_key=True, serialize=False)),
                ("module_name", models.CharField(max_length=255)),
                ("description", models.TextField(blank=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "modules",
            },
        ),
        migrations.CreateModel(
            name="SystemConfigurations",
            fields=[
                ("config_id", models.IntegerField(primary_key=True, serialize=False)),
                ("key", models.CharField(max_length=255, unique=True)),
                ("value", models.TextField()),
                ("description", models.TextField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "system_configurations",
            },
        ),
        migrations.CreateModel(
            name="SystemHealth",
            fields=[
                ("health_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("service_name", models.CharField(max_length=255)),
                ("status", models.CharField(max_length=255)),
                ("last_checked", models.CharField(max_length=255)),
                ("uptime_percentage", models.FloatField(blank=True, null=True)),
            ],
            options={
                "db_table": "system_health",
            },
        ),
    ]
