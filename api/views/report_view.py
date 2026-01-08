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


class ReportViewSet(viewsets.ModelViewSet):
    queryset = Reports.objects.all()
    serializer_class = ReportSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return Reports.objects.filter(generated_by=self.request.user)
    
    def perform_create(self, serializer):
        serializer.save(generated_by=self.request.user, status='pending')
    
    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        """Review a report"""
        report = self.get_object()
        report.reviewed_by = request.user
        report.status = request.data.get('status', 'reviewed')
        report.save()
        return Response({'message': 'Report reviewed successfully'})