"""Isolated mobile authentication endpoints for active tenant users."""

from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from api.models import Users
from api.docs.auth_docs import (
    member_change_password_docs,
    member_login_docs,
    member_logout_docs,
    member_me_docs,
    member_password_reset_confirm_docs,
    member_password_reset_request_docs,
    member_register_docs,
    member_resend_otp_docs,
    member_token_refresh_docs,
    member_verify_otp_docs,
)
from api.permissions import IsActiveMobileTenantUser, get_active_membership
from api.serializers import (
    MemberChangePasswordSerializer,
    MemberMobileLoginSerializer,
    TenantPasswordResetConfirmSerializer,
    TenantPasswordResetRequestSerializer,
    UserSerializer,
)
from api.services.auth_service import (
    change_authenticated_user_password,
    get_tenant_login_context,
    request_tenant_password_reset,
    reset_tenant_password,
    start_member_mobile_login,
)
from api.views.auth_view import RememberMeTokenRefreshSerializer
from api.views.user_view import UserAccountSetupView


class MemberTokenRefreshSerializer(RememberMeTokenRefreshSerializer):
    """Refresh only tokens belonging to an active mobile tenant user."""

    def validate(self, attrs):
        refresh = RefreshToken(attrs["refresh"])
        user = Users.objects.filter(user_id=refresh.get("user_id")).first()
        organization_id = refresh.get("organization_id")
        if not user or not organization_id or not get_active_membership(user, organization=organization_id):
            from rest_framework.exceptions import AuthenticationFailed
            raise AuthenticationFailed("This refresh token is not authorized for mobile authentication.")
        from rest_framework_simplejwt.utils import get_md5_hash_password
        from rest_framework.exceptions import AuthenticationFailed
        membership = get_active_membership(user, organization=organization_id)
        if not user.is_active or membership.organization.status not in {'active', 'trial'}:
            raise AuthenticationFailed('This refresh token is no longer authorized.')
        if refresh.get('member_password_hash') and refresh['member_password_hash'] != get_md5_hash_password(user.password):
            raise AuthenticationFailed('This refresh token is no longer valid.')
        password_changed_at = getattr(user, "password_changed_at", None)
        if password_changed_at and refresh.get("iat", 0) < int(password_changed_at.timestamp()):
            from rest_framework.exceptions import AuthenticationFailed
            raise AuthenticationFailed("This refresh token is no longer valid.")
        return super().validate(attrs)


@member_token_refresh_docs
class MemberTokenRefreshView(TokenRefreshView):
    serializer_class = MemberTokenRefreshSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'tenant_login'


@member_register_docs
class MemberRegistrationView(UserAccountSetupView):
    """Delegates member registration to the existing invitation setup flow."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'tenant_login'
    http_method_names = ['post', 'options']

    def get(self, request):
        from rest_framework.exceptions import MethodNotAllowed
        raise MethodNotAllowed('GET')

    def post(self, request):
        from django.db import transaction
        from rest_framework.exceptions import ValidationError, PermissionDenied
        from api.models import Invitations
        token = request.data.get("token")
        if not isinstance(token, str) or not token or len(token) > 255:
            return Response({"token": ["An invitation token is required."]}, status=400)
        with transaction.atomic():
            invitation = Invitations.objects.select_for_update().filter(token=token, purpose=Invitations.PURPOSE_USER_ACCESS).first()
            if invitation:
                if invitation.status == Invitations.STATUS_ACCEPTED:
                    raise ValidationError({'code': 'invitation_used', 'message': 'This invitation has already been used.'})
                if not invitation.provisioned_membership_id or not invitation.invited_role_id:
                    raise ValidationError({'token': 'This invitation is not available for mobile account setup.'})
                if invitation.organization.status not in {'active', 'trial'} or invitation.provisioned_membership.membership_status in {'suspended', 'removed'}:
                    raise PermissionDenied('This invitation is no longer available.')
            return super().post(request, token)


@member_login_docs
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def member_login(request):
    serializer = MemberMobileLoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    result, status_code = start_member_mobile_login(
        serializer.validated_data["login_identifier"], serializer.validated_data["password"],
        request, subdomain=serializer.validated_data["organization_identifier"],
        remember=bool(serializer.validated_data.get("remember", False)),
    )
    return Response(result, status=status_code)


member_login.throttle_scope = "tenant_login"
member_login.cls.throttle_scope = "tenant_login"


@member_logout_docs
@api_view(["POST"])
@permission_classes([IsActiveMobileTenantUser])
def member_logout(request):
    # Import locally to keep this module dependent on the shared logout service only.
    from api.services.auth_service import logout_user_session
    from rest_framework.exceptions import ValidationError
    from rest_framework_simplejwt.exceptions import TokenError
    raw = request.data.get('refresh')
    if not isinstance(raw, str) or not raw:
        raise ValidationError({'refresh': 'The current refresh token is required.'})
    try:
        token = RefreshToken(raw)
        if str(token.get('user_id')) != str(request.user.pk) or str(token.get('organization_id')) != str(request.member_membership.organization_id):
            raise ValidationError({'refresh': 'Refresh token does not match this authenticated context.'})
        token.blacklist()
    except TokenError:
        raise ValidationError({'refresh': 'Invalid or revoked refresh token.'})
    return Response(logout_user_session(request.user, request))


@member_me_docs
@api_view(["GET"])
@permission_classes([IsActiveMobileTenantUser])
def member_me(request):
    return Response({
        "user": UserSerializer(request.user).data,
        **get_tenant_login_context(request.user, request.member_membership.organization,
                                   request.member_membership),
    })


@member_change_password_docs
@api_view(["POST"])
@permission_classes([IsActiveMobileTenantUser])
def member_change_password(request):
    serializer = MemberChangePasswordSerializer(
        data=request.data,
        context={"request": request},
    )
    serializer.is_valid(raise_exception=True)
    return Response(change_authenticated_user_password(
        request.user,
        serializer.validated_data["new_password"],
        request,
    ))


@member_password_reset_request_docs
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def member_forgot_password(request):
    serializer = TenantPasswordResetRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response(request_tenant_password_reset(
        serializer.validated_data["email"],
        serializer.validated_data["organization_hint"]["subdomain"], request, bind_organization=True,
    ))


member_forgot_password.throttle_scope = "tenant_password_reset_request"
member_forgot_password.cls.throttle_scope = "tenant_password_reset_request"


@member_password_reset_confirm_docs
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def member_reset_password(request):
    from django.core import signing
    from api.models import Organizations
    from rest_framework.exceptions import PermissionDenied
    serializer = TenantPasswordResetConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        wrapped = signing.loads(serializer.validated_data['token'], salt='member-password-reset', max_age=900)
        if wrapped['subdomain'] != serializer.validated_data['organization_hint']['subdomain'] or wrapped['uid'] != serializer.validated_data['uid']:
            raise signing.BadSignature
        reset_token = wrapped['token']
    except (signing.BadSignature, KeyError, TypeError):
        return Response({'error': 'Invalid or expired tenant reset link'}, status=400)
    if not Organizations.objects.filter(subdomain=wrapped['subdomain'], status__in=['active', 'trial']).exists():
        raise PermissionDenied('Organisation access is restricted.')
    result, status_code = reset_tenant_password(
        serializer.validated_data["uid"], reset_token,
        serializer.validated_data["new_password"],
        serializer.validated_data["organization_hint"]["subdomain"], request,
    )
    return Response(result, status=status_code)


member_reset_password.throttle_scope = "tenant_password_reset_confirm"
member_reset_password.cls.throttle_scope = "tenant_password_reset_confirm"
