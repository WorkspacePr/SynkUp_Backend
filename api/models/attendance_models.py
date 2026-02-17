from django.db import models


class AttendanceSession(models.Model):

    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('active', 'Active'),
        ('closed', 'Closed'),
        ('cancelled', 'Cancelled'),
    ]

    session_id = models.BigAutoField(primary_key=True)

    organization = models.ForeignKey(
        'Organizations',
        on_delete=models.CASCADE,
        related_name='attendance_sessions'
    )

    unit = models.ForeignKey(
        'Unit',
        on_delete=models.CASCADE,
        related_name='attendance_sessions'
    )

    audience = models.ForeignKey(
        'OrganizationAudience',
        on_delete=models.CASCADE,
        related_name='attendance_sessions'
    )

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='draft'
    )

    start_time = models.DateTimeField()
    end_time = models.DateTimeField()

    created_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'attendance_sessions'


class AttendanceRecord(models.Model):

    STATUS_CHOICES = [
        ('present', 'Present'),
        ('late', 'Late'),
        ('absent', 'Absent'),
        ('excused', 'Excused'),
    ]

    record_id = models.BigAutoField(primary_key=True)

    session = models.ForeignKey(
        AttendanceSession,
        on_delete=models.CASCADE,
        related_name='records'
    )

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='present'
    )

    marked_at = models.DateTimeField(auto_now_add=True)

    marked_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True,
        related_name='marked_attendance'
    )

    class Meta:
        db_table = 'attendance_records'
        unique_together = ('session', 'user')
