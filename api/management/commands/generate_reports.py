from django.core.management.base import BaseCommand
from api.models import ReportGenerationJob
from api.services.report_service import generate_report


class Command(BaseCommand):
    help = 'Processes queued report generation jobs. Run this from a worker, not a web process.'

    def handle(self, *args, **options):
        ids = list(ReportGenerationJob.objects.filter(status='queued').order_by('created_at').values_list('report_id', flat=True))
        for report_id in ids:
            generate_report(report_id)
        self.stdout.write(self.style.SUCCESS(f'Processed {len(ids)} report job(s).'))
