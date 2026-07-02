from django.core.exceptions import ValidationError
from django.db import models


class TenantAuditLog(models.Model):
    RESULT_SUCCESS = "success"
    RESULT_FAILED = "failed"
    RESULT_DENIED = "denied"

    RESULT_CHOICES = [
        (RESULT_SUCCESS, "Success"),
        (RESULT_FAILED, "Failed"),
        (RESULT_DENIED, "Denied"),
    ]

    organization = models.ForeignKey(
        "Organizations",
        on_delete=models.CASCADE,
        related_name="tenant_audit_logs",
    )
    actor_user = models.ForeignKey(
        "Users",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tenant_audit_logs",
    )
    actor_role = models.CharField(max_length=100, blank=True, null=True)
    action = models.CharField(max_length=255)
    action_category = models.CharField(max_length=100)
    target_entity_type = models.CharField(max_length=100)
    target_entity_id = models.CharField(max_length=100, blank=True, null=True)
    target_display = models.CharField(max_length=255, blank=True, null=True)
    unit = models.ForeignKey(
        "Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tenant_audit_logs",
    )
    audience = models.ForeignKey(
        "OrganizationAudience",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tenant_audit_logs",
    )
    result = models.CharField(
        max_length=20,
        choices=RESULT_CHOICES,
        default=RESULT_SUCCESS,
    )
    reason = models.TextField(blank=True, null=True)
    before_data = models.JSONField(default=dict, blank=True)
    after_data = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.CharField(max_length=255, blank=True, null=True)
    user_agent = models.CharField(max_length=512, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "tenant_audit_logs"
        ordering = ["-created_at", "-id"]

    def clean(self):
        super().clean()
        if not self.organization_id:
            raise ValidationError({"organization": "Organization is required."})
        if self.unit and self.unit.organization_id != self.organization_id:
            raise ValidationError({"unit": "Unit must belong to the same organization."})
        if self.audience and self.audience.organization_id != self.organization_id:
            raise ValidationError({"audience": "Audience must belong to the same organization."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Tenant audit logs are append-only and cannot be updated.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Tenant audit logs are append-only and cannot be deleted.")


class PlatformAuditLog(models.Model):
    RESULT_SUCCESS = "success"
    RESULT_FAILED = "failed"
    RESULT_DENIED = "denied"

    RESULT_CHOICES = [
        (RESULT_SUCCESS, "Success"),
        (RESULT_FAILED, "Failed"),
        (RESULT_DENIED, "Denied"),
    ]

    actor_user = models.ForeignKey(
        "Users",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="platform_audit_logs",
    )
    actor_platform_role = models.CharField(max_length=100, blank=True, null=True)
    action = models.CharField(max_length=255)
    action_category = models.CharField(max_length=100)
    target_entity_type = models.CharField(max_length=100)
    target_entity_id = models.CharField(max_length=100, blank=True, null=True)
    target_display = models.CharField(max_length=255, blank=True, null=True)
    organization = models.ForeignKey(
        "Organizations",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="platform_audit_logs",
    )
    result = models.CharField(
        max_length=20,
        choices=RESULT_CHOICES,
        default=RESULT_SUCCESS,
    )
    reason = models.TextField(blank=True, null=True)
    before_data = models.JSONField(default=dict, blank=True)
    after_data = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.CharField(max_length=255, blank=True, null=True)
    user_agent = models.CharField(max_length=512, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "platform_audit_logs"
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Platform audit logs are append-only and cannot be updated.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Platform audit logs are append-only and cannot be deleted.")
