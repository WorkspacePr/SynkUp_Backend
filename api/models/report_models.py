"""Tenant-scoped, asynchronously generated exports."""
from django.db import models


class Reports(models.Model):
    REPORT_TYPES = [(value, label) for value, label in (
        ("attendance_summary", "Attendance Summary"), ("user_roster", "User Roster"),
        ("audience_report", "Audience Report"), ("unit_overview", "Unit Overview"),
    )]
    SCOPE_CHOICES = [(value, label) for value, label in (
        ("organization", "Organization-Wide"), ("unit", "Unit Restricted"),
        ("audience", "Audience Restricted"),
    )]
    STATUS_CHOICES = [(value, value.replace("_", " ").title()) for value in ("generating", "ready", "failed", "expired")]

    # Kept as the legacy public primary key. New records are allocated by the service.
    report_id = models.IntegerField(primary_key=True)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE, related_name='generated_reports', null=True, blank=True)
    generated_by = models.ForeignKey('Users', on_delete=models.CASCADE, related_name='generated_reports')
    report_type = models.CharField(max_length=64, choices=REPORT_TYPES)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    scope = models.CharField(max_length=32, choices=SCOPE_CHOICES, default='organization')
    unit = models.ForeignKey('Unit', on_delete=models.SET_NULL, null=True, blank=True, related_name='reports')
    audience = models.ForeignKey('OrganizationAudience', on_delete=models.SET_NULL, null=True, blank=True, related_name='reports')
    filters = models.JSONField(default=dict, blank=True)
    requested_format = models.CharField(max_length=16, default='csv')
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default='generating')
    file_key = models.CharField(max_length=512, blank=True, null=True)
    file_name = models.CharField(max_length=255, blank=True, null=True)
    file_size = models.BigIntegerField(null=True, blank=True)
    content_type = models.CharField(max_length=128, blank=True, null=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    failure_code = models.CharField(max_length=64, blank=True, null=True)
    failure_detail = models.TextField(blank=True, null=True)  # never serialized
    idempotency_key = models.CharField(max_length=128, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    reviewed_by = models.ForeignKey('Users', on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_reports')

    class Meta:
        db_table = 'reports'
        indexes = [models.Index(fields=['organization', 'status', 'created_at']), models.Index(fields=['organization', 'idempotency_key'])]


class ReportGenerationJob(models.Model):
    STATUS_CHOICES = [(value, value.title()) for value in ('queued', 'running', 'failed', 'completed')]
    report = models.OneToOneField(Reports, on_delete=models.CASCADE, related_name='generation_job')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='queued')
    attempts = models.PositiveIntegerField(default=0)
    error_detail = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'report_generation_jobs'
