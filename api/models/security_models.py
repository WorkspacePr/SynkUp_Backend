"""
Security Models
Authentication and security-related models
"""
from django.db import models
from django.utils import timezone


class LoginSessions(models.Model):
    """Track user login sessions"""

    session_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    ip_address = models.CharField(max_length=255, blank=True, null=True)
    device_info = models.CharField(max_length=255, blank=True, null=True)
    login_time = models.CharField(max_length=255, blank=True, null=True)
    logout_time = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        db_table = 'login_sessions'


class TwoFactorAuth(models.Model):
    """Two-factor authentication settings"""

    tfa_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    tfa_type = models.CharField(max_length=255, blank=True, null=True)
    secret_key = models.CharField(max_length=255, blank=True, null=True)
    is_enabled = models.BooleanField(default=False)
    created_at = models.CharField(max_length=255)

    class Meta:
        db_table = 'two_factor_auth'


class EmailOTPCodes(models.Model):
    """Email-based OTP codes"""

    otp_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    code_hash = models.CharField(max_length=128)
    purpose = models.CharField(max_length=32)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "email_otp_codes"

    @property
    def is_expired(self):
        from django.utils import timezone
        return timezone.now() >= self.expires_at


class RememberTokens(models.Model):
    """Remember me tokens"""

    token_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    token_value = models.CharField(max_length=255)
    expires_at = models.CharField(max_length=255)

    class Meta:
        db_table = 'remember_tokens'


class PasswordResetRequests(models.Model):
    """Password reset token management"""

    reset_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    reset_token = models.CharField(max_length=255)
    expires_at = models.CharField(max_length=255)
    used = models.BooleanField(default=False)

    class Meta:
        db_table = 'password_reset_requests'


class OrganizationRegistrationVerification(models.Model):
    """Verification state for organization registration email confirmation."""

    verification_id = models.BigAutoField(primary_key=True)
    email = models.EmailField(max_length=255)
    organization_name = models.CharField(max_length=255)
    subdomain = models.CharField(max_length=255)
    code_hash = models.CharField(max_length=128)
    code_expires_at = models.DateTimeField()
    code_used = models.BooleanField(default=False)
    code_verified_at = models.DateTimeField(null=True, blank=True)
    verification_token_hash = models.CharField(max_length=128, blank=True, null=True)
    verification_token_expires_at = models.DateTimeField(null=True, blank=True)
    token_used = models.BooleanField(default=False)
    token_used_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    last_sent_at = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_registration_verifications"
        indexes = [
            models.Index(fields=["email", "created_at"]),
            models.Index(fields=["subdomain", "created_at"]),
        ]

    @property
    def is_code_expired(self):
        return timezone.now() >= self.code_expires_at

    @property
    def is_token_expired(self):
        if self.verification_token_expires_at is None:
            return True
        return timezone.now() >= self.verification_token_expires_at


class TenantLoginChallenge(models.Model):
    """Shared tenant login challenge state for OTP verification."""

    tenant_login_challenge_id = models.BigAutoField(primary_key=True)
    challenge_id = models.CharField(max_length=128, unique=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)
    membership = models.ForeignKey('OrganizationUsers', on_delete=models.CASCADE)
    email = models.EmailField(max_length=255)
    remember = models.BooleanField(default=False)
    otp_purpose = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenant_login_challenges"
        indexes = [
            models.Index(fields=["challenge_id"]),
            models.Index(fields=["user", "organization"]),
            models.Index(fields=["expires_at"]),
        ]


class PendingEmailChange(models.Model):
    """One-time, tenant-bound verification state for an account email change."""
    email_change_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE, related_name='pending_email_changes')
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)
    old_email = models.EmailField(max_length=255)
    new_email = models.EmailField(max_length=255)
    token_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'pending_email_changes'
        indexes = [models.Index(fields=['user', 'organization']), models.Index(fields=['expires_at'])]
