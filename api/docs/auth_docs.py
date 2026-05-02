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
)

# ------------------------------------------------------------
# Register
# ------------------------------------------------------------
register_docs = extend_schema(
    tags=["Authentication"],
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
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Request Password Reset Email
# ------------------------------------------------------------
request_reset_docs = extend_schema(
    tags=["Authentication"],
    request=PasswordResetEmailRequest,
    responses={200: PasswordResetSimpleResponse}
)

# ------------------------------------------------------------
# Perform Password Reset
# ------------------------------------------------------------
reset_docs = extend_schema(
    tags=["Authentication"],
    request=DoResetRequest,
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Authenticated User Profile
# ------------------------------------------------------------
profile_docs = extend_schema(
    tags=["Authentication"],
    responses={200: ProfileResponse}
)
