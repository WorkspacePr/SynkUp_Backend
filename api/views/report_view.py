"""
Report Management Views
Handles report generation and review
"""
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import Reports
from ..serializers import ReportSerializer
from ..services.plan_enforcement_service import enforce_plan_limit_or_raise
from ..services.tenant_context_service import require_tenant_context


class ReportViewSet(viewsets.ModelViewSet):
    queryset = Reports.objects.all()
    serializer_class = ReportSerializer
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)
    
    def get_queryset(self):
        return Reports.objects.filter(generated_by=self.request.user)
    
    def perform_create(self, serializer):
        enforce_plan_limit_or_raise(
            self.request.organization,
            "create_report",
            user=self.request.user,
            request=self.request,
        )
        serializer.save(generated_by=self.request.user, status='pending')
    
    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        """Review a report"""
        report = self.get_object()
        report.reviewed_by = request.user
        report.status = request.data.get('status', 'reviewed')
        report.save()
        return Response({'message': 'Report reviewed successfully'})
