from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from api.models import OrganizationSubscription


class Command(BaseCommand):
    help = 'Backfill missing trial end dates without extending previously expired trials.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--days', type=int, default=14)

    def handle(self, *args, **options):
        if options['days'] < 0:
            raise ValueError('Days must be nonnegative.')
        queryset = OrganizationSubscription.objects.filter(status='trial', trial_ends_at__isnull=True)
        count = queryset.count()
        if options['apply']:
            for sub in queryset.iterator():
                # Subscription has no creation timestamp. Anchor to organization
                # creation if available, otherwise expire immediately for review.
                created = getattr(sub.organization, 'created_at', None)
                sub.trial_ends_at = (created + timedelta(days=options['days'])) if created else timezone.now()
                sub.save(update_fields=['trial_ends_at', 'updated_at'])
        self.stdout.write(f'Trial rows: {count}; updated: {count if options["apply"] else 0}')
