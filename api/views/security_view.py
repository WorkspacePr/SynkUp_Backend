"""
Security Views
Handles Two-Factor Authentication and Login Sessions
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.utils import timezone
import pyotp

from ..models import TwoFactorAuth, LoginSessions
from ..serializers import TwoFactorAuthSerializer, LoginSessionSerializer

# Two Factor Authentication Setup and Verification
class TwoFactorAuthViewSet(viewsets.ModelViewSet):
    queryset = TwoFactorAuth.objects.all()
    serializer_class = TwoFactorAuthSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return TwoFactorAuth.objects.filter(user=self.request.user)
    
    @action(detail=False, methods=['post'])
    def enable(self, request):
        """Enable 2FA for user"""
        # Generate secret key
        secret = pyotp.random_base32()
        
        tfa, created = TwoFactorAuth.objects.get_or_create(
            user=request.user,
            defaults={
                'tfa_type': 'totp',
                'secret_key': secret,
                'is_enabled': False,
                'created_at': timezone.now().isoformat()
            }
        )
        
        if not created:
            tfa.secret_key = secret
            tfa.save()
        
        # Generate QR code URL
        totp = pyotp.TOTP(secret)
        qr_url = totp.provisioning_uri(
            name=request.user.email,
            issuer_name='Your App Name'
        )
        
        return Response({
            'secret': secret,
            'qr_url': qr_url,
            'message': 'Scan QR code with authenticator app'
        })
    
    @action(detail=False, methods=['post'])
    def verify(self, request):
        """Verify 2FA code"""
        code = request.data.get('code')
        
        try:
            tfa = TwoFactorAuth.objects.get(user=request.user)
            totp = pyotp.TOTP(tfa.secret_key)
            
            if totp.verify(code):
                tfa.is_enabled = True
                tfa.save()
                return Response({'message': '2FA enabled successfully'})
            return Response({'error': 'Invalid code'}, 
                          status=status.HTTP_400_BAD_REQUEST)
        except TwoFactorAuth.DoesNotExist:
            return Response({'error': '2FA not set up'}, 
                          status=status.HTTP_404_NOT_FOUND)

# Login Session Management
class LoginSessionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = LoginSessions.objects.all()
    serializer_class = LoginSessionSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return LoginSessions.objects.filter(
            user=self.request.user
        ).order_by('-session_id')