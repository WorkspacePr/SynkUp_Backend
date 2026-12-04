import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class AttendanceSession(models.Model):
    DRAFT, SCHEDULED, LIVE = "DRAFT", "SCHEDULED", "LIVE"
    COMPLETED, LOCKED, ARCHIVED, CANCELLED = "COMPLETED", "LOCKED", "ARCHIVED", "CANCELLED"
    EXPIRED = "EXPIRED"
    STATUS_CHOICES = [(v, v.title()) for v in (DRAFT, SCHEDULED, LIVE, COMPLETED, LOCKED, ARCHIVED, CANCELLED, EXPIRED)]
    TRANSITIONS = {DRAFT: {SCHEDULED, CANCELLED}, SCHEDULED: {LIVE, CANCELLED}, LIVE: {COMPLETED}, COMPLETED: {LOCKED, ARCHIVED}, LOCKED: {ARCHIVED}, ARCHIVED: set(), CANCELLED: set()}
    ALLOWED_QR_INTERVALS = (15, 20, 30, 45, 60)

    session_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('Organizations', on_delete=models.PROTECT, related_name='attendance_sessions')
    unit = models.ForeignKey('Unit', on_delete=models.PROTECT, related_name='attendance_sessions')
    audience = models.ForeignKey('OrganizationAudience', on_delete=models.PROTECT, related_name='attendance_sessions')
    created_by = models.ForeignKey('Users', on_delete=models.PROTECT, related_name='created_attendance_sessions')
    name = models.CharField(max_length=255)
    scheduled_date = models.DateField()
    scheduled_start_at = models.DateTimeField()
    scheduled_end_at = models.DateTimeField()
    actual_started_at = models.DateTimeField(null=True, blank=True)
    actual_ended_at = models.DateTimeField(null=True, blank=True)
    attendance_finalized_at = models.DateTimeField(null=True, blank=True)
    late_allowance_minutes = models.PositiveSmallIntegerField()
    eligibility_rule = models.JSONField(default=dict)
    qr_refresh_interval_seconds = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=DRAFT)
    is_archived = models.BooleanField(default=False)
    locked_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    cancellation_reason = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'attendance_sessions'
        indexes = [models.Index(fields=['organization', 'status', 'scheduled_date'], name='sess_org_status_date'), models.Index(fields=['organization', 'unit', 'scheduled_date'], name='sess_org_unit_date'), models.Index(fields=['organization', 'audience', 'scheduled_start_at'], name='sess_org_aud_start')]
        constraints = [models.CheckConstraint(condition=Q(scheduled_end_at__gt=models.F('scheduled_start_at')), name='session_end_after_start'), models.CheckConstraint(condition=Q(late_allowance_minutes__gte=0, late_allowance_minutes__lte=120), name='session_late_allowance_range'), models.CheckConstraint(condition=Q(qr_refresh_interval_seconds__in=(15, 20, 30, 45, 60)), name='session_allowed_qr_interval')]

    def __init__(self,*args,**kwargs):
        # Constructor aliases keep validation callers on the retired pre-v1 model from crashing.
        if 'title' in kwargs: kwargs['name']=kwargs.pop('title')
        if 'start_time' in kwargs: kwargs['scheduled_start_at']=kwargs.pop('start_time')
        if 'end_time' in kwargs: kwargs['scheduled_end_at']=kwargs.pop('end_time')
        start=kwargs.get('scheduled_start_at')
        if start and 'scheduled_date' not in kwargs: kwargs['scheduled_date']=start.date()
        if not args:
            kwargs.setdefault('late_allowance_minutes',15); kwargs.setdefault('eligibility_rule',{'type':'audience_members'}); kwargs.setdefault('qr_refresh_interval_seconds',30)
        super().__init__(*args,**kwargs)

    @property
    def title(self): return self.name
    @property
    def start_time(self): return self.scheduled_start_at
    @property
    def end_time(self): return self.scheduled_end_at

    @property
    def id(self): return self.session_id

    def display_status(self, now):
        if self.status == self.SCHEDULED:
            if now >= self.scheduled_end_at:
                return 'expired'
            if now >= self.scheduled_start_at:
                return 'ready_to_start'
        if self.status == self.LIVE:
            return 'completed' if now >= self.scheduled_end_at else 'active'
        return self.status.lower()

    def can_transition_to(self, target): return target in self.TRANSITIONS.get(self.status, set())

    def clean(self):
        super().clean()
        self.name = (self.name or '').strip()
        if not self.name: raise ValidationError({'name': 'Session name is required.'})
        if self.unit_id and self.unit.organization_id != self.organization_id: raise ValidationError({'unit': 'Unit must belong to the same organization.'})
        if self.audience_id and (self.audience.organization_id != self.organization_id or self.audience.unit_id != self.unit_id): raise ValidationError({'audience': 'Audience must belong to the selected unit and organization.'})
        if self.scheduled_start_at and self.scheduled_end_at and self.scheduled_end_at <= self.scheduled_start_at: raise ValidationError({'scheduled_end_at': 'End time must be after start time.'})
        if self.scheduled_start_at and self.scheduled_date != self.scheduled_start_at.date(): raise ValidationError({'scheduled_date': 'Scheduled date must match scheduled start.'})
        if self.late_allowance_minutes is not None and not 0 <= self.late_allowance_minutes <= 120: raise ValidationError({'late_allowance_minutes': 'Must be between 0 and 120.'})
        if self.qr_refresh_interval_seconds not in self.ALLOWED_QR_INTERVALS: raise ValidationError({'qr_refresh_interval_seconds': 'Unsupported QR interval.'})
        if not isinstance(self.eligibility_rule, dict) or self.eligibility_rule.get('type') != 'audience_members': raise ValidationError({'eligibility_rule': 'MVP supports only {"type": "audience_members"}.'})
        self.is_archived = self.status == self.ARCHIVED

    def save(self, *args, **kwargs): self.full_clean(); return super().save(*args, **kwargs)


class AttendanceQRToken(models.Model):
    token_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('Organizations', on_delete=models.PROTECT)
    unit = models.ForeignKey('Unit', on_delete=models.PROTECT)
    audience = models.ForeignKey('OrganizationAudience', on_delete=models.PROTECT)
    session = models.ForeignKey(AttendanceSession, on_delete=models.PROTECT, related_name='qr_tokens')
    generation = models.PositiveIntegerField()
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        db_table = 'attendance_qr_tokens'
        constraints = [models.UniqueConstraint(fields=['session', 'generation'], name='uniq_session_qr_generation')]
        indexes = [models.Index(fields=['session', 'expires_at'], name='qr_session_expiry')]


class AttendanceRecord(models.Model):
    PRESENT, LATE, ABSENT = 'PRESENT', 'LATE', 'ABSENT'
    STATUS_CHOICES = [(PRESENT, 'Present'), (LATE, 'Late'), (ABSENT, 'Absent')]
    record_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('Organizations', on_delete=models.PROTECT, related_name='attendance_records')
    unit = models.ForeignKey('Unit', on_delete=models.PROTECT, related_name='attendance_records')
    audience = models.ForeignKey('OrganizationAudience', on_delete=models.PROTECT, related_name='attendance_records')
    session = models.ForeignKey(AttendanceSession, on_delete=models.PROTECT, related_name='records')
    user = models.ForeignKey('Users', on_delete=models.PROTECT, related_name='attendance_records')
    recorded_at_server = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    validation_result = models.CharField(max_length=64, default='ATTENDANCE_RECORDED')
    creation_source = models.CharField(max_length=32, default='QR_CHECK_IN')
    qr_token_id = models.UUIDField(null=True, blank=True)
    original_status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    corrected_status = models.CharField(max_length=20, choices=STATUS_CHOICES, null=True, blank=True)
    correction_reason = models.TextField(null=True, blank=True)
    corrected_by = models.ForeignKey('Users', on_delete=models.PROTECT, null=True, blank=True, related_name='attendance_corrections')
    corrected_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        db_table = 'attendance_records'
        constraints = [models.UniqueConstraint(fields=['session', 'user'], name='uniq_attendance_user_session')]
        indexes = [models.Index(fields=['organization', 'session', 'recorded_at_server'], name='att_org_sess_recorded'), models.Index(fields=['organization', 'audience', 'status'], name='att_org_aud_status')]


class AttendanceRejectionEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('Organizations', on_delete=models.PROTECT)
    session = models.ForeignKey(AttendanceSession, on_delete=models.PROTECT, related_name='rejection_events', null=True, blank=True)
    user = models.ForeignKey('Users', on_delete=models.PROTECT, null=True, blank=True)
    code = models.CharField(max_length=64)
    token_fingerprint = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        db_table = 'attendance_rejection_events'
        indexes = [models.Index(fields=['organization', 'session', 'created_at'], name='att_reject_session_time')]


class SessionRealtimeEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey('Organizations', on_delete=models.PROTECT)
    session = models.ForeignKey(AttendanceSession, on_delete=models.PROTECT, related_name='realtime_events')
    event_type = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        db_table = 'session_realtime_events'
        indexes = [models.Index(fields=['session', 'id'], name='session_event_cursor')]
