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
)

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

login_docs = extend_schema(
    request=LoginRequest,
    responses={
        200: LoginStep1Response,
        400: OpenApiResponse(description="Invalid credentials")
    }
)

verify_otp_docs = extend_schema(
    request=VerifyLoginOtpRequest,
    responses={
        200: VerifyLoginOtpResponse,
        400: OpenApiResponse(description="Invalid or expired OTP")
    }
)

resend_otp_docs = extend_schema(
    request=ResendLoginOtpRequest,
    responses={
        200: SimpleMessageResponse
    }
)

logout_docs = extend_schema(
    responses={200: SimpleMessageResponse}
)

request_reset_docs = extend_schema(
    request=PasswordResetEmailRequest,
    responses={200: PasswordResetSimpleResponse}
)

reset_docs = extend_schema(
    request=DoResetRequest,
    responses={200: SimpleMessageResponse}
)
