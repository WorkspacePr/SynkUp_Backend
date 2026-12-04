from django.db import models


class MemberPreference(models.Model):
    membership = models.OneToOneField('OrganizationUsers', on_delete=models.CASCADE)
    session_alerts_enabled = models.BooleanField(default=True)


class MemberScanRequest(models.Model):
    membership = models.ForeignKey('OrganizationUsers', on_delete=models.CASCADE)
    key = models.CharField(max_length=128)
    fingerprint = models.CharField(max_length=64)
    response = models.JSONField()
    status_code = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['membership', 'key'], name='unique_member_scan_key')]
