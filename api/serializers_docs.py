from rest_framework import serializers
from .serializers import UserSerializer, OrganizationSerializer


class RegisterRequest(serializers.Serializer):
    username = serializers.CharField()
    email = serializers.EmailField()
    password = serializers.CharField(min_length=8)
    password_confirm = serializers.CharField()


class TokenPair(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class RegisterResponse(serializers.Serializer):
    message = serializers.CharField()
    user = UserSerializer()                 # reuse your model serializer
    tokens = TokenPair()


class LoginRequest(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField()


class LoginStep1Response(serializers.Serializer):
    message = serializers.CharField()
    user_id = serializers.IntegerField()


class VerifyLoginOtpRequest(serializers.Serializer):
    user_id = serializers.IntegerField()
    code = serializers.CharField(max_length=6)
    remember = serializers.BooleanField(required=False, default=False)


class VerifyLoginOtpResponse(serializers.Serializer):
    message = serializers.CharField()
    tokens = TokenPair()
    user = UserSerializer()


class ResendLoginOtpRequest(serializers.Serializer):
    # Option A: use user_id returned from login step 1
    user_id = serializers.IntegerField(required=False)
    # Option B: allow email if you prefer (optional)
    email = serializers.EmailField(required=False)

    def validate(self, data):
        if not data.get("user_id") and not data.get("email"):
            raise serializers.ValidationError("Provide user_id or email.")
        return data


class SimpleMessageResponse(serializers.Serializer):
    message = serializers.CharField()


class TenantOrganizationHintRequest(serializers.Serializer):
    subdomain = serializers.CharField()


class TenantLoginRequest(serializers.Serializer):
    organization_hint = TenantOrganizationHintRequest(required=False)
    email = serializers.EmailField()
    password = serializers.CharField()
    remember = serializers.BooleanField(required=False, default=False)


class TenantUserSummary(serializers.Serializer):
    user_id = serializers.IntegerField()
    email = serializers.EmailField()
    first_name = serializers.CharField(allow_null=True)
    last_name = serializers.CharField(allow_null=True)


class TenantOrganizationSummary(serializers.Serializer):
    organization_id = serializers.IntegerField()
    name = serializers.CharField()
    subdomain = serializers.CharField()
    status = serializers.CharField()


class TenantMembershipSummary(serializers.Serializer):
    membership_id = serializers.IntegerField()
    membership_status = serializers.CharField()
    membership_type = serializers.CharField()
    is_primary_admin = serializers.BooleanField()
    unit_id = serializers.IntegerField(allow_null=True)


class TenantAccessSummary(serializers.Serializer):
    roles = serializers.ListField(child=serializers.CharField())
    permissions = serializers.ListField(child=serializers.CharField())
    unit_scope = serializers.ListField(child=serializers.IntegerField())
    audience_scope = serializers.ListField(child=serializers.IntegerField())
    has_org_wide_role = serializers.BooleanField()


class TenantOnboardingSummary(serializers.Serializer):
    status = serializers.CharField(allow_null=True)
    current_step = serializers.CharField(allow_null=True)
    launched = serializers.BooleanField()


class TenantLoginStep1Response(serializers.Serializer):
    message = serializers.CharField()
    requires_otp = serializers.BooleanField()
    challenge_id = serializers.CharField()
    user = TenantUserSummary()
    organization = TenantOrganizationSummary()
    membership = TenantMembershipSummary()
    access = TenantAccessSummary()
    onboarding = TenantOnboardingSummary()
    redirect_target = serializers.CharField()


class TenantLoginVerifyRequest(serializers.Serializer):
    challenge_id = serializers.CharField()
    code = serializers.CharField(max_length=6)


class TenantLoginVerifyResponse(serializers.Serializer):
    message = serializers.CharField()
    tokens = TokenPair()
    user = TenantUserSummary()
    organization = TenantOrganizationSummary()
    membership = TenantMembershipSummary()
    access = TenantAccessSummary()
    onboarding = TenantOnboardingSummary()
    redirect_target = serializers.CharField()


class MemberIdentityResponse(TenantLoginVerifyResponse):
    tokens = None
    message = None


class TenantLoginResendRequest(serializers.Serializer):
    challenge_id = serializers.CharField()


class TenantPasswordResetRequest(serializers.Serializer):
    organization_hint = TenantOrganizationHintRequest()
    email = serializers.EmailField()


class TenantPasswordResetResendRequest(serializers.Serializer):
    organization_hint = TenantOrganizationHintRequest()
    email = serializers.EmailField()


class TenantPasswordResetConfirmRequest(serializers.Serializer):
    organization_hint = TenantOrganizationHintRequest()
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(min_length=8)


class TenantPasswordChangeRequiredResponse(serializers.Serializer):
    code = serializers.CharField(default="password_change_required")
    message = serializers.CharField(
        default="Your administrator password has expired and must be changed before you can sign in."
    )
    reset_required = serializers.BooleanField(default=True)
    password_expires_in_days = serializers.IntegerField(default=0)


class TenantDiscoveryRequest(serializers.Serializer):
    subdomain = serializers.CharField()


class TenantDiscoveryOrganizationResponse(serializers.Serializer):
    organization_id = serializers.IntegerField()
    name = serializers.CharField()
    subdomain = serializers.CharField()
    domain = serializers.CharField()
    logo = serializers.CharField(allow_null=True)
    status = serializers.CharField()


class TenantDiscoveryAuthenticationResponse(serializers.Serializer):
    email_password = serializers.BooleanField()
    google_sso = serializers.BooleanField()
    microsoft_sso = serializers.BooleanField()


class TenantDiscoveryResponse(serializers.Serializer):
    success = serializers.BooleanField()
    organization = TenantDiscoveryOrganizationResponse()
    authentication = TenantDiscoveryAuthenticationResponse()
    next_step = serializers.CharField()


class PasswordResetEmailRequest(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetSimpleResponse(serializers.Serializer):
    message = serializers.CharField()


class DoResetRequest(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(min_length=8)


class ProfileResponse(serializers.Serializer):
    user = UserSerializer()


class PaginatedOrganizationListResponse(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = OrganizationSerializer(many=True)


class OrganizationRetrieveOrganizationalInfo(serializers.Serializer):
    name = serializers.CharField(allow_null=True)
    official_email = serializers.EmailField(allow_null=True)
    organization_type = serializers.CharField(allow_null=True)
    industry_sector = serializers.CharField(allow_null=True)
    subdomain = serializers.CharField(allow_null=True)
    country = serializers.CharField(allow_null=True)
    city = serializers.CharField(allow_null=True)
    amount_of_users = serializers.IntegerField()
    number_of_units = serializers.IntegerField()
    number_of_audiences = serializers.IntegerField()


class OrganizationRetrieveAdminInfo(serializers.Serializer):
    first_name = serializers.CharField(allow_null=True)
    last_name = serializers.CharField(allow_null=True)
    username = serializers.CharField(allow_null=True)
    email = serializers.EmailField(allow_null=True)
    account_status = serializers.CharField(allow_null=True)
    access_level = serializers.CharField(allow_null=True)


class OrganizationRetrieveBillingInfo(serializers.Serializer):
    plan = serializers.CharField(allow_null=True)
    amount_monthly = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        allow_null=True
    )
    amount_yearly = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        allow_null=True
    )
    next_due_date = serializers.DateTimeField(allow_null=True)
    trial_ends_at = serializers.DateTimeField(allow_null=True)


class OrganizationRetrieveEnabledModule(serializers.Serializer):
    module_id = serializers.IntegerField()
    module_name = serializers.CharField()


class OrganizationRetrieveFormData(serializers.Serializer):
    name = serializers.CharField(allow_null=True)
    official_email = serializers.EmailField(allow_null=True)
    organization_type = serializers.CharField(allow_null=True)
    industry_sector = serializers.CharField(allow_null=True)
    country = serializers.CharField(allow_null=True)
    city = serializers.CharField(allow_null=True)
    subdomain = serializers.CharField(allow_null=True)
    plan = serializers.CharField(allow_null=True)
    first_name = serializers.CharField(allow_null=True)
    last_name = serializers.CharField(allow_null=True)
    email = serializers.EmailField(allow_null=True)


class OrganizationRetrieveResponse(serializers.Serializer):
    organizational_info = OrganizationRetrieveOrganizationalInfo()
    admin_info = OrganizationRetrieveAdminInfo()
    billing_info = OrganizationRetrieveBillingInfo()
    enabled_modules = OrganizationRetrieveEnabledModule(many=True)
    form_data = OrganizationRetrieveFormData()
