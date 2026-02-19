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


class PasswordResetEmailRequest(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetSimpleResponse(serializers.Serializer):
    message = serializers.CharField()


class DoResetRequest(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(min_length=8)
