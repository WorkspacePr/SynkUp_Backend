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
        "Validates a tenant-scoped login request and sends a one-time password challenge for that tenant context. "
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
    description="Verifies the tenant-scoped OTP challenge and returns authenticated tokens for the resolved tenant.",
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
    description="Resends the OTP challenge for an in-progress tenant login flow.",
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
        "Sends a tenant-scoped password reset link when the account has active membership in the resolved organization. "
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
    description="Resends a tenant-scoped password reset link when the account still has active membership in the resolved organization.",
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
        "Validates a tenant-scoped password reset token and updates the password only when the organization membership is still active. "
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
