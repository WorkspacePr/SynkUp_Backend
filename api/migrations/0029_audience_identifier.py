from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [('api', '0028_pending_email_change')]

    operations = [
        migrations.AddField(
            model_name='organizationaudience', name='identifier',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AddConstraint(
            model_name='organizationaudience',
            constraint=models.UniqueConstraint(
                condition=Q(identifier__isnull=False),
                fields=('unit', 'identifier'), name='uniq_audience_identifier_per_unit',
            ),
        ),
    ]
