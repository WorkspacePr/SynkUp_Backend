from django.http import FileResponse
from django.core import signing
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.models import ReportGenerationJob, Reports
from api.pagination import StandardResultsSetPagination
from api.permissions import TENANT_SUPER_ADMIN, user_has_organization_role
from api.serializers import ReportRequestSerializer, ReportSerializer
from api.services.audit_service import log_tenant_action
from api.services.report_service import (SAFE_FAILURE_MESSAGE, expire_if_needed, request_report,
                                         resolve_scope, signed_download_url)
from api.services.report_storage import get_report_storage
from api.services.tenant_context_service import require_tenant_context
from api.docs.report_docs import (create_report_docs, download_report_docs, list_reports_docs,
                                  regenerate_report_docs, retrieve_report_docs)


@extend_schema_view(list=list_reports_docs, create=create_report_docs, retrieve=retrieve_report_docs)
class ReportViewSet(viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs); require_tenant_context(request)

    def get_queryset(self):
        org = self.request.organization
        qs = Reports.objects.filter(organization=org).select_related('generated_by', 'unit', 'audience')
        if not user_has_organization_role(self.request.user, org, {TENANT_SUPER_ADMIN}):
            # Admins can only see reports they generated; this prevents scope inference.
            qs = qs.filter(generated_by=self.request.user)
        for report in qs.filter(status='ready', expires_at__lte=timezone.now()): expire_if_needed(report)
        return qs

    def list(self, request):
        qs = self.get_queryset()
        search = request.query_params.get('search')
        if search:
            from django.db.models import Q
            qs = qs.filter(Q(name__icontains=search) | Q(report_type__icontains=search))
        for field in ('report_type', 'status'):
            if request.query_params.get(field): qs = qs.filter(**{field: request.query_params[field]})
        if request.query_params.get('generated_by'):
            if not user_has_organization_role(request.user, request.organization, {TENANT_SUPER_ADMIN}): raise PermissionDenied('Only Super Admin can filter by requesting user.')
            qs = qs.filter(generated_by_id=request.query_params['generated_by'])
        if request.query_params.get('generated_after'): qs = qs.filter(created_at__date__gte=request.query_params['generated_after'])
        if request.query_params.get('generated_before'): qs = qs.filter(created_at__date__lte=request.query_params['generated_before'])
        ordering = request.query_params.get('ordering', '-created_at')
        if ordering not in {'created_at', '-created_at', 'name', '-name', 'report_type', '-report_type', 'status', '-status'}:
            raise ValidationError({'ordering': 'Unsupported ordering field.'})
        page = self.paginate_queryset(qs.order_by(ordering, '-report_id'))
        data = ReportSerializer(page or qs, many=True, context={'request': request}).data
        for item, report in zip(data, page or qs):
            download_url = signed_download_url(report, request)
            item['download_url'] = download_url
            item['download_eligible'] = bool(download_url)
        return self.get_paginated_response(data) if page is not None else Response(data)

    def create(self, request):
        serializer = ReportRequestSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        report = request_report(organization=request.organization, user=request.user, validated_data=serializer.validated_data, request=request)
        data = ReportSerializer(report, context={'request': request}).data; data.update({'download_url': None, 'download_eligible': False})
        return Response(data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        report = expire_if_needed(self.get_object()); data = ReportSerializer(report, context={'request': request}).data
        download_url = signed_download_url(report, request)
        data.update({'download_url': download_url, 'download_eligible': bool(download_url)})
        return Response(data)

    def get_object(self):
        report = self.get_queryset().filter(report_id=self.kwargs['pk']).first()
        if not report: raise NotFound('Report was not found in your tenant scope.')
        return report

    @action(detail=True, methods=['post'])
    @regenerate_report_docs
    def regenerate(self, request, pk=None):
        report = self.get_object()
        if report.status not in {'failed', 'expired'}: raise ValidationError({'status': 'Only failed or expired reports can be regenerated.'})
        resolve_scope(user=request.user, organization=request.organization, scope=report.scope, unit_id=report.unit_id, audience_id=report.audience_id)
        with transaction.atomic():
            report.status='generating'; report.file_key=None; report.file_name=None; report.file_size=None; report.content_type=None; report.expires_at=None; report.completed_at=None; report.failure_code=None; report.failure_detail=None; report.save()
            ReportGenerationJob.objects.update_or_create(report=report, defaults={'status':'queued', 'attempts':0, 'error_detail':None, 'started_at':None, 'finished_at':None})
        log_tenant_action(organization=request.organization, actor_user=request.user, action='Report regenerated', action_category='report', target_entity_type='report', target_entity_id=report.report_id, target_display=report.name, unit=report.unit, audience=report.audience, request=request, metadata={'scope': report.scope})
        return Response(ReportSerializer(report).data)

    @action(detail=True, methods=['get'], url_path='download')
    @download_report_docs
    def download(self, request, pk=None):
        report = expire_if_needed(self.get_object())
        if report.status == 'expired': return Response({'status':'expired', 'message':'This report has expired. Regenerate it to download a fresh copy.'}, status=410)
        if report.status != 'ready': raise ValidationError({'status': 'Report is not ready for download.'})
        try:
            payload = signing.loads(request.query_params.get('token', ''), salt='report-download', max_age=24 * 60 * 60)
        except signing.BadSignature:
            raise PermissionDenied('This download link is invalid or has expired.')
        if payload.get('report_id') != report.report_id or payload.get('organization_id') != request.organization.organization_id or payload.get('user_id') != request.user.user_id or payload.get('file_key') != report.file_key:
            raise PermissionDenied('This download link is not authorized for the current tenant context.')
        storage = get_report_storage()
        if not report.file_key or not storage.exists(report.file_key): raise NotFound('Report file is no longer available.')
        log_tenant_action(organization=request.organization, actor_user=request.user, action='Report downloaded', action_category='report', target_entity_type='report', target_entity_id=report.report_id, target_display=report.name, unit=report.unit, audience=report.audience, request=request, metadata={'scope': report.scope})
        return FileResponse(storage.open(report.file_key, 'rb'), as_attachment=True, filename=report.file_name or 'report.csv', content_type=report.content_type or 'text/csv')
