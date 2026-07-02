from django.db import models
from django.core.exceptions import ValidationError


# ============================================================
# ATTENDANCE SESSION
# ============================================================

class AttendanceSession(models.Model):
    """
    Represents a single attendance event/session
    (e.g., Lecture, Meeting, Service, Class).
    """

    # Possible lifecycle states of a session
    STATUS_CHOICES = [
        ('draft', 'Draft'),          # Created but not yet active
        ('active', 'Active'),        # Currently ongoing / open
        ('closed', 'Closed'),        # Completed session
        ('cancelled', 'Cancelled'),  # Cancelled before completion
    ]

    session_id = models.BigAutoField(primary_key=True)

    # Organization that owns this session
    organization = models.ForeignKey(
        'Organizations',
        on_delete=models.CASCADE,
        related_name='attendance_sessions'
    )

    # Unit (Department/Branch/etc.) under the organization
    unit = models.ForeignKey(
        'Unit',
        on_delete=models.CASCADE,
        related_name='attendance_sessions'
    )

    # Specific audience/group this session is for
    audience = models.ForeignKey(
        'OrganizationAudience',
        on_delete=models.CASCADE,
        related_name='attendance_sessions'
    )

    # Session details
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)

    # Current session status
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='draft'
    )

    # Time window for attendance
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()

    # Creator of the session
    created_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True
    )

    # Audit timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'attendance_sessions'

    def clean(self):
        super().clean()

        if self.unit and self.unit.organization_id != self.organization_id:
            raise ValidationError({
                'unit': 'Unit must belong to the same organization.'
            })

        if self.audience and self.audience.organization_id != self.organization_id:
            raise ValidationError({
                'audience': 'Audience must belong to the same organization.'
            })

        if self.audience and self.unit and self.audience.unit_id != self.unit_id:
            raise ValidationError({
                'audience': 'Audience must belong to the selected unit.'
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


# ============================================================
# ATTENDANCE RECORD
# ============================================================

class AttendanceRecord(models.Model):
    """
    Stores attendance status of a user for a specific session.
    One record per user per session.
    """

    STATUS_CHOICES = [
        ('present', 'Present'),
        ('late', 'Late'),
        ('absent', 'Absent'),
        ('excused', 'Excused'),
    ]

    record_id = models.BigAutoField(primary_key=True)

    # The session this record belongs to
    session = models.ForeignKey(
        AttendanceSession,
        on_delete=models.CASCADE,
        related_name='records'
    )

    # User whose attendance is being recorded
    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE
    )

    # Attendance status
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='present'
    )

    # When the attendance was marked
    marked_at = models.DateTimeField(auto_now_add=True)

    # User who marked the attendance (e.g., Admin/Teacher)
    marked_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True,
        related_name='marked_attendance'
    )

    class Meta:
        db_table = 'attendance_records'

        # Prevent duplicate attendance entries for the same user in a session
        unique_together = ('session', 'user')
