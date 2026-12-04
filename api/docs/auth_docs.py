"""
Authentication API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiExample
from api.serializers_docs import (
    RegisterRequest,
    RegisterResponse,
    LoginRequest,
    LoginStep1Response,
    VerifyLoginOtpRequest,
    VerifyLoginOtpResponse,
    ResendLoginOtpRequest,
    SimpleMessageResponse,
    PasswordResetEmailRequest,
    PasswordResetSimpleResponse,
    DoResetRequest,
    ProfileResponse,
    TenantLoginRequest,
    TenantLoginResendRequest,
    TenantLoginStep1Response,
    TenantLoginVerifyRequest,
    TenantLoginVerifyResponse,
    TenantDiscoveryRequest,
    TenantDiscoveryResponse,
    TenantPasswordResetRequest,
    TenantPasswordResetResendRequest,
    TenantPasswordResetConfirmRequest,
    TenantPasswordChangeRequiredResponse,
)
from api.serializers import UserSerializer
from api.serializers_docs import MemberIdentityResponse, TokenPair

# ------------------------------------------------------------
# Register
# ------------------------------------------------------------
register_docs = extend_schema(
    tags=["Authentication"],
    summary="Register a new user",
    description="Creates a new user account and returns the registered user payload when validation succeeds.",
    request=RegisterRequest,
    responses={
        201: RegisterResponse,
        400: OpenApiResponse(description="Validation error")
    },
    examples=[
        OpenApiExample(
            "Register Example",
            value={
                "username": "john_doe",
                "email": "john@email.com",
                "password": "StrongPass123",
                "password_confirm": "StrongPass123"
            }
        )
    ]
)

# ------------------------------------------------------------
# Login (Step 1 - Send OTP)
# ------------------------------------------------------------
login_docs = extend_schema(
    tags=["Authentication"],
    summary="Start login with OTP",
    description="Validates the supplied credentials and sends a one-time password challenge for login completion.",
    request=LoginRequest,
    responses={
        200: LoginStep1Response,
        400: OpenApiResponse(description="Invalid credentials")
    }
)

# ------------------------------------------------------------
# Verify Login OTP
# ------------------------------------------------------------
verify_otp_docs = extend_schema(
    tags=["Authentication"],
    summary="Verify login OTP",
    description="Verifies the submitted login OTP and returns the authenticated session tokens when the code is valid.",
    request=VerifyLoginOtpRequest,
    responses={
        200: VerifyLoginOtpResponse,
        400: OpenApiResponse(description="Invalid or expired OTP")
    }
)


# ------------------------------------------------------------
# Resend Login OTP
# ------------------------------------------------------------
resend_otp_docs = extend_schema(
    tags=["Authentication"],
    summary="Resend login OTP",
    description="Resends a fresh login OTP for an existing authentication challenge.",
    request=ResendLoginOtpRequest,
    responses={
        200: SimpleMessageResponse
    }
)

# ------------------------------------------------------------
# Logout
# ------------------------------------------------------------
logout_docs = extend_schema(
    tags=["Authentication"],
    summary="Log out the current user",
    description="Logs out the authenticated user and invalidates the active session or token pair.",
    request=None,
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Tenant Login (Step 1 - Send OTP)
# ------------------------------------------------------------
tenant_login_docs = extend_schema(
    tags=["Tenant Authentication"],
    summary="Start tenant login with OTP",
    description=(
        "Validates a tenant-administrator login request and sends a one-time password challenge for that tenant context. "
        "Members cannot use this admin-website authentication surface. "
        "If the user is a tenant administrator or owner and their password is older than the configured monthly "
        "security window, this endpoint returns `password_change_required` instead of starting login. "
        "Use `POST /api/auth/tenant/password-reset/request/` to start the password change flow and "
        "`POST /api/auth/tenant/password-reset/confirm/` to save the new password."
    ),
    request=TenantLoginRequest,
    responses={
        200: TenantLoginStep1Response,
        400: OpenApiResponse(description="Invalid tenant login request"),
        403: OpenApiResponse(
            response=TenantPasswordChangeRequiredResponse,
            description="Tenant login denied or password change required",
        ),
    },
)


# ------------------------------------------------------------
# Tenant Verify Login OTP
# ------------------------------------------------------------
tenant_verify_otp_docs = extend_schema(
    tags=["Tenant Authentication"],
    summary="Verify tenant login OTP",
    description="Verifies a tenant-administrator OTP challenge and returns authenticated tokens for the resolved tenant. Members are denied.",
    request=TenantLoginVerifyRequest,
    responses={
        200: TenantLoginVerifyResponse,
        400: OpenApiResponse(description="Invalid or expired tenant login OTP"),
        403: OpenApiResponse(description="Tenant login denied"),
    },
)


# ------------------------------------------------------------
# Tenant Resend Login OTP
# ------------------------------------------------------------
tenant_resend_otp_docs = extend_schema(
    tags=["Tenant Authentication"],
    summary="Resend tenant login OTP",
    description="Resends an OTP challenge for an in-progress tenant-administrator login flow. Members are denied.",
    request=TenantLoginResendRequest,
    responses={
        200: SimpleMessageResponse,
        400: OpenApiResponse(description="Invalid or expired tenant login challenge"),
    },
)

# ------------------------------------------------------------
# Tenant Discovery
# ------------------------------------------------------------
tenant_discovery_docs = extend_schema(
    tags=["Tenant Authentication"],
    summary="Find tenant organization",
    description="Normalizes a subdomain-like organization hint, resolves the matching organization, and returns only branding and supported authentication methods.",
    request=TenantDiscoveryRequest,
    responses={
        200: TenantDiscoveryResponse,
        400: OpenApiResponse(description="Invalid discovery request"),
        404: OpenApiResponse(description="Organization not found"),
        403: OpenApiResponse(description="Organization suspended"),
    },
)

# ------------------------------------------------------------
# Tenant Password Reset Request
# ------------------------------------------------------------
tenant_password_reset_request_docs = extend_schema(
    tags=["Tenant Authentication"],
    summary="Request tenant password reset",
    description=(
        "Sends a tenant-administrator password reset link when the account has an active administrator membership in the resolved organization. "
        "This is also the recovery entrypoint for tenant administrators whose password has expired."
    ),
    request=TenantPasswordResetRequest,
    responses={200: PasswordResetSimpleResponse},
)


# ------------------------------------------------------------
# Tenant Password Reset Resend
# ------------------------------------------------------------
tenant_password_reset_resend_docs = extend_schema(
    tags=["Tenant Authentication"],
    summary="Resend tenant password reset link",
    description="Resends a tenant-administrator password reset link when the account still has active administrator membership in the resolved organization.",
    request=TenantPasswordResetResendRequest,
    responses={200: PasswordResetSimpleResponse},
)


# ------------------------------------------------------------
# Tenant Password Reset Confirm
# ------------------------------------------------------------
tenant_password_reset_confirm_docs = extend_schema(
    tags=["Tenant Authentication"],
    summary="Confirm tenant password reset",
    description=(
        "Validates a tenant-administrator password reset token and updates the password only when administrator membership is still active. "
        "Use this endpoint to complete an expired-password change after a tenant login attempt returns `password_change_required`."
    ),
    request=TenantPasswordResetConfirmRequest,
    responses={
        200: SimpleMessageResponse,
        400: OpenApiResponse(description="Invalid reset request"),
        403: OpenApiResponse(description="Tenant password reset denied"),
    },
)

# ------------------------------------------------------------
# Member Authentication (Mobile)
# ------------------------------------------------------------
member_login_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Log in to the member mobile app",
    description=(
        "Resolves the tenant, validates an email or staff/matric identifier and password, and issues JWT tokens directly. "
        "This mobile authentication surface accepts any active tenant membership, including Members and tenant administrators."
    ),
    request={"application/json": {"type": "object", "required": ["organization_identifier", "login_identifier", "password"], "properties": {
        "organization_identifier": {"type": "string"}, "login_identifier": {"type": "string"},
        "password": {"type": "string", "format": "password"}, "remember": {"type": "boolean"},
    }}},
    responses={
        200: TenantLoginVerifyResponse,
        400: OpenApiResponse(description="Invalid member login request"),
        403: OpenApiResponse(description="Tenant membership is not active"),
    },
)

member_discovery_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Find member mobile organization",
    description="Normalizes an organization identifier, resolves the organization, and returns only branding and supported authentication methods before mobile login.",
    request=TenantDiscoveryRequest,
    responses={
        200: TenantDiscoveryResponse,
        400: OpenApiResponse(description="Invalid organization identifier"),
        403: OpenApiResponse(description="Organization suspended"),
        404: OpenApiResponse(description="Organization not found"),
    },
)

member_register_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Complete member mobile account setup",
    description="Accepts an existing user-access invitation once and completes account setup. Then log in to obtain tokens. No public self-registration. Reused, expired, revoked or mismatched invitations are rejected.",
    request={
        "application/json": {
            "type": "object",
            "required": ["token"],
            "properties": {
                "token": {"type": "string"},
                "password": {"type": "string", "format": "password"},
                "password_confirm": {"type": "string", "format": "password"},
            },
        }
    },
    responses={200: {'type': 'object', 'required': ['message', 'invitation_id', 'organization_id', 'user_id', 'created_user', 'already_accepted'],
        'properties': {'message': {'type': 'string'}, 'invitation_id': {'type': 'integer'}, 'organization_id': {'type': 'integer'},
        'user_id': {'type': 'integer'}, 'created_user': {'type': 'boolean'}, 'already_accepted': {'type': 'boolean'}}},
        400: OpenApiResponse(description="Invalid, expired, revoked or consumed invitation or invalid password."),
        403: OpenApiResponse(description="Organisation or membership restricted."),
        404: OpenApiResponse(description="User-access invitation not found."),
        429: OpenApiResponse(description="Authentication rate limit exceeded.")},
)

member_token_refresh_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Refresh member mobile token",
    description="Rotates a refresh token only when its user still has active tenant membership.",
    request={
        "application/json": {
            "type": "object",
            "required": ["refresh"],
            "properties": {"refresh": {"type": "string"}},
        }
    },
    responses={200: TokenPair, 400: OpenApiResponse(description='Missing refresh token.'),
               401: OpenApiResponse(description='Invalid, expired, revoked or no longer authorised refresh token.'),
               429: OpenApiResponse(description='Authentication rate limit exceeded.')},
)

member_change_password_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Change current mobile user password",
    description=(
        "Requires an active mobile tenant token. Confirms the current password, applies the configured password policy, "
        "and revokes active sessions and older mobile refresh tokens."
    ),
    request={
        "application/json": {
            "type": "object",
            "required": ["current_password", "new_password", "new_password_confirm"],
            "properties": {
                "current_password": {"type": "string", "format": "password"},
                "new_password": {"type": "string", "format": "password"},
                "new_password_confirm": {"type": "string", "format": "password"},
            },
        }
    },
    responses={
        200: SimpleMessageResponse,
        400: OpenApiResponse(description="Invalid current password or new password"),
        401: OpenApiResponse(description="Authentication credentials were not provided or are invalid"),
        403: OpenApiResponse(description="Tenant membership is not active"),
    },
)

member_verify_otp_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Verify member mobile login OTP",
    description="Verifies the mobile tenant OTP challenge and returns authenticated tenant tokens.",
    request=TenantLoginVerifyRequest,
    responses={
        200: TenantLoginVerifyResponse,
        400: OpenApiResponse(description="Invalid or expired member login OTP"),
        403: OpenApiResponse(description="Tenant membership is not active"),
    },
)

member_resend_otp_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Resend member mobile login OTP",
    description="Resends the OTP challenge for an in-progress mobile tenant login flow.",
    request=TenantLoginResendRequest,
    responses={
        200: SimpleMessageResponse,
        400: OpenApiResponse(description="Invalid or expired member login challenge"),
        403: OpenApiResponse(description="Tenant membership is not active"),
    },
)

member_logout_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Log out the current mobile tenant user",
    description="Requires the current refresh token in the body. Validates its user and organisation binding and blacklists it. The access JWT remains valid until expiry; delete both tokens on the client.",
    request={'application/json': {'type': 'object', 'required': ['refresh'], 'properties': {'refresh': {'type': 'string'}}}},
    responses={200: SimpleMessageResponse, 400: OpenApiResponse(description='Current matching refresh token required.'),
        401: OpenApiResponse(description='Bearer JWT required.'), 403: OpenApiResponse(description='Active membership required.')},
)

member_me_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Get current mobile tenant user",
    description="Returns the authenticated user, tenant membership, access summary, onboarding summary, and redirect target.",
    responses={200: MemberIdentityResponse, 401: OpenApiResponse(description='Bearer JWT required.'),
        403: OpenApiResponse(description='Active unrestricted organisation membership required.')},
)

member_password_reset_request_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Request member mobile password reset",
    description="Sends a tenant-scoped password reset link for an active mobile tenant membership.",
    request=TenantPasswordResetRequest,
    responses={200: PasswordResetSimpleResponse},
)

member_password_reset_confirm_docs = extend_schema(
    tags=["Member Authentication"],
    summary="Confirm member mobile password reset",
    description="Validates a signed organisation-bound reset token (15 minute lifetime), rechecks active membership and updates the password using the shared reset service. Tokens are single-use and cannot be used for another organisation. Older unbound mobile links must be requested again.",
    request=TenantPasswordResetConfirmRequest,
    responses={
        200: SimpleMessageResponse,
        400: OpenApiResponse(description="Invalid reset request"),
        403: OpenApiResponse(description="Tenant membership is not active"),
    },
)

# ------------------------------------------------------------
# Request Password Reset Email
# ------------------------------------------------------------
request_reset_docs = extend_schema(
    tags=["Authentication"],
    summary="Request password reset",
    description="Sends a password reset link or token to the user's email address when the account is eligible.",
    request=PasswordResetEmailRequest,
    responses={200: PasswordResetSimpleResponse}
)

# ------------------------------------------------------------
# Perform Password Reset
# ------------------------------------------------------------
reset_docs = extend_schema(
    tags=["Authentication"],
    summary="Reset password",
    description="Validates the reset token and updates the user's password.",
    request=DoResetRequest,
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Authenticated User Profile
# ------------------------------------------------------------
profile_docs = extend_schema(
    tags=["Authentication"],
    methods=["GET"],
    summary="Get authenticated user profile",
    description="Returns the current authenticated user's profile details.",
    responses={200: ProfileResponse}
)


profile_patch_docs = extend_schema(
    tags=["Authentication"],
    methods=["PATCH"],
    summary="Update authenticated user profile",
    description="Applies partial updates to the current authenticated user's profile and returns the updated profile payload.",
    request=UserSerializer,
    responses={200: ProfileResponse}
)
