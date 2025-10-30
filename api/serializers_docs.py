from rest_framework import serializers
from .serializers import UserSerializer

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

class VerifyLoginOtpResponse(serializers.Serializer):
    message = serializers.CharField()
    tokens = TokenPair()
    user = UserSerializer()

class PasswordResetEmailRequest(serializers.Serializer):
    email = serializers.EmailField()

class PasswordResetSimpleResponse(serializers.Serializer):
    message = serializers.CharField()
    
class DoResetRequest(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(min_length=8)
