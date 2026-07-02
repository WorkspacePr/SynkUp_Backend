from django.core.exceptions import ValidationError
from django.db import models


ONBOARDING_STEP_DEFINITIONS = [
    ("organization_profile", 1, True),
    ("primary_admin", 2, True),
    ("plan_selection", 3, True),
    ("review_details", 4, True),
    ("unit_setup", 5, True),
    ("admin_invites", 6, False),
    ("audience_setup", 7, True),
    ("launch", 8, True),
]

ONBOARDING_STEP_KEYS = {step_key for step_key, _, _ in ONBOARDING_STEP_DEFINITIONS}


class OrganizationOnboarding(models.Model):
    STATUS_NOT_STARTED = "not_started"
    STATUS_IN_PROGRESS = "in_progress"
    STATUS_COMPLETED = "completed"
    STATUS_ABANDONED = "abandoned"

    STATUS_CHOICES = [
        (STATUS_NOT_STARTED, "Not Started"),
        (STATUS_IN_PROGRESS, "In Progress"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_ABANDONED, "Abandoned"),
    ]

    organization = models.OneToOneField(
        "Organizations",
        on_delete=models.CASCADE,
        related_name="onboarding",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_NOT_STARTED,
    )
    current_step = models.CharField(max_length=100, blank=True, null=True)
    started_by = models.ForeignKey(
        "Users",
        on_delete=models.SET_NULL,
        null=True,
        related_name="started_onboardings",
    )
    completed_by = models.ForeignKey(
        "Users",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="completed_onboardings",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    abandoned_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_onboarding"

    def clean(self):
        super().clean()

        if self.current_step and self.current_step not in ONBOARDING_STEP_KEYS:
            raise ValidationError({
                "current_step": "Current step must be a valid onboarding step key."
            })

        if self.current_step and self.pk and not self.steps.filter(step_key=self.current_step).exists():
            raise ValidationError({
                "current_step": "Current step must match an existing onboarding step."
            })


class OrganizationOnboardingStep(models.Model):
    STATUS_PENDING = "pending"
    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_SKIPPED = "skipped"
    STATUS_BLOCKED = "blocked"

    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_SKIPPED, "Skipped"),
        (STATUS_BLOCKED, "Blocked"),
    ]

    onboarding = models.ForeignKey(
        "OrganizationOnboarding",
        on_delete=models.CASCADE,
        related_name="steps",
    )
    organization = models.ForeignKey(
        "Organizations",
        on_delete=models.CASCADE,
        related_name="onboarding_steps",
    )
    step_key = models.CharField(max_length=100)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
    )
    order = models.PositiveIntegerField()
    required = models.BooleanField(default=True)
    completed_by = models.ForeignKey(
        "Users",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="completed_onboarding_steps",
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    skipped_by = models.ForeignKey(
        "Users",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="skipped_onboarding_steps",
    )
    skipped_at = models.DateTimeField(null=True, blank=True)
    blocked_reason = models.TextField(blank=True, null=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_onboarding_steps"
        unique_together = ("onboarding", "step_key")
        ordering = ["order"]

    def clean(self):
        super().clean()

        if self.organization_id != self.onboarding.organization_id:
            raise ValidationError({
                "organization": "Step organization must match onboarding organization."
            })

        if self.step_key not in ONBOARDING_STEP_KEYS:
            raise ValidationError({
                "step_key": "Step key must be a supported onboarding step."
            })
