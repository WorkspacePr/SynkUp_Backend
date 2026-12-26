"""Recheck incomplete checkouts and report webhook events needing investigation."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from api.models import BillingWebhookEvent, PaystackCheckout
from api.services.paystack_service import verify_checkout


class Command(BaseCommand):
    help = 'Reconcile pending Paystack checkouts using server verification; report unresolved webhook events.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=100)

    def handle(self, *args, **options):
        processed = 0
        pending = PaystackCheckout.objects.filter(status__in=['pending', 'expired']).order_by('created_at')[:options['limit']]
        for checkout in pending:
            try:
                result = verify_checkout(checkout)
            except Exception as exc:
                self.stderr.write(f'{checkout.reference}: {exc}')
                continue
            if result['status'] == 'success':
                processed += 1
            elif checkout.expires_at < timezone.now():
                self.stderr.write(f'{checkout.reference}: local checkout window expired; provider outcome unresolved, replacement checkout remains blocked.')
        unresolved = BillingWebhookEvent.objects.filter(provider='paystack', processed_at__isnull=True).count()
        self.stdout.write(f'Paid checkouts reconciled: {processed}; unresolved webhook events: {unresolved}')
