from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone
from api.models import AttendanceSession
from api.services.member_service import finalize_session


class Command(BaseCommand):
    help = 'Idempotently finalise absences for ended attendance sessions.'

    def handle(self, **options):
        now = timezone.now()
        from api.services.session_service import close_elapsed_sessions
        close_elapsed_sessions(AttendanceSession.objects.all(), now)
        ids = AttendanceSession.objects.filter(attendance_finalized_at__isnull=True,
            status__in=['LIVE', 'COMPLETED', 'LOCKED', 'ARCHIVED']).filter(
            Q(scheduled_end_at__lte=now) | Q(actual_ended_at__isnull=False) |
            Q(status__in=['COMPLETED', 'LOCKED', 'ARCHIVED'])).values_list('pk', flat=True)
        for pk in ids.iterator():
            finalize_session(pk, now)
        self.stdout.write(self.style.SUCCESS('Attendance finalisation complete.'))
