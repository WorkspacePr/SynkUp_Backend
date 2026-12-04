import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from api.models import ReportGenerationJob
from api.services.report_service import generate_report


class Command(BaseCommand):
    help = 'Processes queued reports once, or continuously with --watch. Run separately from the web server.'

    def add_arguments(self, parser):
        parser.add_argument('--watch', action='store_true', help='Keep polling for queued jobs.')
        parser.add_argument('--interval', type=float, default=3, help='Polling interval in seconds (default: 3).')
        parser.add_argument('--batch-size', type=int, default=25, help='Maximum jobs per polling batch (default: 25).')

    def handle(self, *args, **options):
        from django.core.management.base import CommandError
        if options['interval'] <= 0 or options['batch_size'] <= 0:
            raise CommandError('--interval and --batch-size must be positive.')
        try:
            while True:
                close_old_connections()
                ids = list(ReportGenerationJob.objects.filter(status='queued').order_by(
                    'created_at', 'pk',
                ).values_list('report_id', flat=True)[:options['batch_size']])
                ready = sum(bool(generate_report(report_id)) for report_id in ids)
                if ids or not options['watch']:
                    self.stdout.write(f'Checked {len(ids)} report job(s); {ready} ready.')
                    self.stdout.flush()
                if not options['watch']:
                    # Drain all pending batches for the existing one-shot command.
                    if len(ids) == options['batch_size']:
                        continue
                    break
                time.sleep(options['interval'])
        except KeyboardInterrupt:
            self.stdout.write('Report worker stopped.')
        finally:
            close_old_connections()
