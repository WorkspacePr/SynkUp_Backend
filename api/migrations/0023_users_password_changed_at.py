from django.db import migrations, models
def backfill_password_changed_at(apps, schema_editor):
    Users = apps.get_model("api", "Users")
    Users.objects.filter(password_changed_at__isnull=True).update(
        password_changed_at=models.F("created_at")
    )


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0022_tenant_user_import_batch"),
    ]

    operations = [
        migrations.AddField(
            model_name="users",
            name="password_changed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(
            backfill_password_changed_at,
            migrations.RunPython.noop,
        ),
    ]
