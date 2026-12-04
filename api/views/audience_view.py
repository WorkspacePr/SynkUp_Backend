from django.db import transaction
from django.db.models import Q, Count
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.models import AudienceMember, Invitations, OrganizationAudience, OrganizationUserRole, TenantAuditLog
from api.permissions import CanAccessDashboard, IsTenantSuperOrUnitAdmin, TENANT_AUDIENCE_ADMIN, TENANT_SUPER_ADMIN, user_has_organization_role
from api.services.audit_service import log_tenant_action
from api.services.audience_management_service import (add_members, annotate_audiences, audience_status, require_manage_scope, set_audience_admins, visible_audiences)
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise
from api.services.reference_data_service import get_reference_data, validate_reference_code
from api.services.reference_data_service import get_reference_data, validate_reference_code
from api.services.tenant_context_service import require_tenant_context
from api.services.unit_management_service import apply_sorting, paginate_queryset
from api.docs.audience_docs import (
    AudienceListItemSerializer, AudienceMemberMutationSerializer, create_audience_docs, list_audiences_docs,
    overview_audiences_docs, retrieve_audience_docs, update_audience_docs,
)

SORT_FIELDS = {'name': 'name', 'identifier': 'identifier', 'createdAt': 'created_at', 'members': 'member_count', 'status': 'is_archived'}


class AudienceViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated, IsTenantSuperOrUnitAdmin]
    # Gives schema generation a stable baseline without affecting runtime scoping.
    serializer_class = AudienceListItemSerializer
    queryset = OrganizationAudience.objects.none()

    def get_permissions(self):
        if self.action in {'list', 'retrieve', 'overview'}:
            return [IsAuthenticated(), CanAccessDashboard()]
        return super().get_permissions()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def _org(self):
        return self.request.organization

    def _is_super(self):
        return user_has_organization_role(self.request.user, self._org(), {TENANT_SUPER_ADMIN})

    def _queryset(self):
        return annotate_audiences(visible_audiences(self.request.user, self._org()))

    def _selected_unit_audiences(self):
        queryset = self._queryset()
        unit_id = self.request.query_params.get('unit_id')
        if unit_id is None:
            return queryset
        try:
            unit_id = int(unit_id)
        except (ValueError, TypeError):
            raise ValidationError({'unit_id': ['Enter a valid unit ID.']})
        return queryset.filter(unit_id=unit_id)

    def _audience(self, pk):
        item = self._selected_unit_audiences().filter(audience_id=pk).first()
        if not item:
            raise NotFound('Audience was not found in your allowed scope.')
        return item

    @staticmethod
    def _audience_type(value):
        resolved = validate_reference_code(
            'audience_type',
            value,
            return_normalized=True,
            require_category=True,
        )
        if resolved is None:
            raise ValidationError({'audience_type': ['Select a valid audience type.']})
        return resolved

    @staticmethod
    def _user_summary(user, membership=None):
        return {'id': user.user_id, 'name': (getattr(membership, 'display_name', None) or user.get_full_name() or user.username), 'email': user.email,
                'status': getattr(membership, 'membership_status', None)}

    def _payload(self, audience, detail=False):
        admins = OrganizationUserRole.objects.filter(organization=audience.organization, audience=audience, role__name=TENANT_AUDIENCE_ADMIN).select_related('user').order_by('user__first_name')
        admin_data = [self._user_summary(a.user) for a in admins]
        from api.services.tenant_scope_service import resolve_tenant_scope
        scope = resolve_tenant_scope(self.request)
        manage = scope.is_super_admin or audience.unit_id in scope.unit_ids
        data = {'id': audience.audience_id, 'name': audience.name, 'identifier': audience.identifier,
                'unit': {'id': audience.unit_id, 'name': audience.unit.name}, 'type': audience.audience_type,
                'typeLabel': audience.get_audience_type_display(), 'status': audience_status(audience),
                'assignedAdmins': admin_data, 'assignedAdmin': admin_data[0] if admin_data else None,
                'memberCount': getattr(audience, 'member_count', None) if hasattr(audience, 'member_count') else AudienceMember.objects.filter(audience=audience, is_active=True).count(),
                'pendingCount': getattr(audience, 'pending_count', None) if hasattr(audience, 'pending_count') else Invitations.objects.filter(invited_audience=audience, status='pending').count(),
                'createdAt': audience.created_at, 'updatedAt': audience.updated_at,
                'availableActions': {'view': True, 'edit': manage and not audience.is_archived, 'archive': manage and not audience.is_archived, 'reactivate': manage and audience.is_archived}}
        if detail:
            data.update({'description': audience.description, 'expectedMemberCount': audience.expected_member_count, 'metadata': audience.metadata,
                         'activity': list(TenantAuditLog.objects.filter(organization=audience.organization, audience=audience).order_by('-created_at').values('action', 'result', 'created_at')[:20])})
        return data

    @list_audiences_docs
    def list(self, request):
        qs = self._selected_unit_audiences()
        q = (request.query_params.get('q') or request.query_params.get('search') or '').strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(identifier__icontains=q) | Q(role_assignments__user__email__icontains=q) | Q(role_assignments__user__first_name__icontains=q)).distinct()
        if request.query_params.get('type'):
            qs = qs.filter(audience_type=request.query_params['type'])
        if request.query_params.get('status'):
            wanted = request.query_params['status']
            qs = qs.filter(is_archived=True) if wanted == 'archived' else qs.filter(is_archived=False, is_active=(wanted == 'active'))
        if self._is_super() and request.query_params.get('admin_id'):
            qs = qs.filter(role_assignments__role__name=TENANT_AUDIENCE_ADMIN, role_assignments__user_id=request.query_params['admin_id'])
        qs = apply_sorting(qs, request, SORT_FIELDS, default='name')
        page, pagination = paginate_queryset(request, qs)
        audience_types = get_reference_data(['audience_type']).get('audience_type', [])
        return Response({'data': [self._payload(row) for row in page], 'meta': {'pagination': pagination, 'filters': {'types': [{'value': item['code'], 'label': item['label']} for item in audience_types], 'statuses': ['active', 'inactive', 'archived']}}})

    @action(detail=False, methods=['get'])
    @overview_audiences_docs
    def overview(self, request):
        qs = self._selected_unit_audiences()
        ids = qs.values_list('audience_id', flat=True)
        return Response({'data': {'totalAudiences': qs.count(), 'totalMembers': AudienceMember.objects.filter(audience_id__in=ids, is_active=True).count(), 'distinctAudienceAdmins': OrganizationUserRole.objects.filter(organization=self._org(), audience_id__in=ids, role__name=TENANT_AUDIENCE_ADMIN).values('user_id').distinct().count(), 'pendingInvitations': Invitations.objects.filter(organization=self._org(), invited_audience_id__in=ids, status='pending').count()}})

    @retrieve_audience_docs
    def retrieve(self, request, pk=None):
        return Response({'data': self._payload(self._audience(pk), detail=True)})

    @transaction.atomic
    @create_audience_docs
    def create(self, request):
        unit_id = request.data.get('unit_id') or request.data.get('unit')
        if not self._is_super():
            # Unit is derived from the actor's assignment; a requested foreign unit is rejected.
            allowed = OrganizationUserRole.objects.filter(
                organization=self._org(), user=request.user, role__name='Unit Admin', unit__isnull=False,
            ).values_list('unit_id', flat=True)
            try:
                unit_is_allowed = int(unit_id) in set(allowed)
            except (TypeError, ValueError):
                unit_is_allowed = False
            if not unit_is_allowed:
                raise PermissionDenied('Unit Admin may create audiences only in their assigned unit.')
        from api.models import Unit
        unit = Unit.objects.filter(organization=self._org(), unit_id=unit_id).first()
        if not unit: raise ValidationError({'unit_id': ['Select a valid unit in this organization.']})
        if not (request.data.get('name') or '').strip(): raise ValidationError({'name': ['Audience name is required.']})
        enforce_plan_limit_or_raise(self._org(), 'create_audience', user=request.user, request=request, metadata={'unit_id': unit_id})
        audience_type = self._audience_type(request.data.get('type') or request.data.get('audience_type') or 'team')
        expected_member_count = request.data.get('expected_member_count', request.data.get('expected_members'))
        audience = OrganizationAudience.objects.create(organization=self._org(), unit=unit, name=request.data['name'], identifier=request.data.get('identifier') or None, audience_type=audience_type, description=request.data.get('description') or '', expected_member_count=expected_member_count)
        ids = request.data.get('assigned_admin_ids') or []
        if ids: set_audience_admins(audience=audience, actor=request.user, user_ids=ids)
        log_tenant_action(organization=self._org(), actor_user=request.user, action='Created audience', action_category='audience', target_entity_type='organization_audience', target_entity_id=audience.audience_id, target_display=audience.name, unit=unit, audience=audience, request=request)
        return Response({'data': self._payload(audience)}, status=status.HTTP_201_CREATED)

    @transaction.atomic
    @update_audience_docs
    def partial_update(self, request, pk=None):
        audience = self._audience(pk); require_manage_scope(request.user, audience)
        if audience.is_archived and request.data.get('status') != 'active': raise ValidationError({'status': ['Archived audiences only accept reactivation.']})
        for source, target in [('name','name'), ('identifier','identifier'), ('description','description'), ('expected_member_count','expected_member_count'), ('expected_members','expected_member_count')]:
            if source in request.data: setattr(audience, target, request.data[source])
        if 'type' in request.data or 'audience_type' in request.data:
            audience.audience_type = self._audience_type(request.data.get('type') or request.data.get('audience_type'))
        if 'status' in request.data:
            s=request.data['status']
            if s not in {'active','inactive','archived'}: raise ValidationError({'status': ['Invalid audience status.']})
            audience.is_archived=s=='archived'; audience.is_active=s=='active'
        audience.save()
        if 'assigned_admin_ids' in request.data: set_audience_admins(audience=audience, actor=request.user, user_ids=request.data['assigned_admin_ids'], replace=True)
        log_tenant_action(organization=self._org(), actor_user=request.user, action='Updated audience', action_category='audience', target_entity_type='organization_audience', target_entity_id=audience.audience_id, target_display=audience.name, unit=audience.unit, audience=audience, request=request)
        return Response({'data': self._payload(audience)})

    @action(detail=True, methods=['get', 'post', 'delete'], url_path='admins')
    @extend_schema(methods=['GET'], tags=['Tenant - Audiences'], summary='List assigned Audience Admins')
    @extend_schema(methods=['POST'], tags=['Tenant - Audiences'], summary='Assign Audience Admins', request=AudienceMemberMutationSerializer)
    @extend_schema(methods=['DELETE'], tags=['Tenant - Audiences'], summary='Remove Audience Admins', request=AudienceMemberMutationSerializer)
    def admins(self, request, pk=None):
        audience=self._audience(pk)
        if request.method == 'GET': return Response({'data': self._payload(audience)['assignedAdmins']})
        require_manage_scope(request.user, audience); ids=request.data.get('user_ids') or [request.data.get('user_id')]
        if not all(ids): raise ValidationError({'user_ids':['Provide user_id or user_ids.']})
        if request.method == 'POST': set_audience_admins(audience=audience, actor=request.user, user_ids=ids); action='Assigned Audience Admin'
        else:
            active_ops=audience.attendance_sessions.filter(status='active').exists()
            remaining=OrganizationUserRole.objects.filter(organization=self._org(), audience=audience, role__name=TENANT_AUDIENCE_ADMIN).exclude(user_id__in=ids)
            if active_ops and not remaining.exists(): raise ValidationError({'user_ids':['Cannot remove the last Audience Admin while active sessions exist.']})
            OrganizationUserRole.objects.filter(organization=self._org(), audience=audience, role__name=TENANT_AUDIENCE_ADMIN, user_id__in=ids).delete(); action='Removed Audience Admin'
        log_tenant_action(organization=self._org(), actor_user=request.user, action=action, action_category='audience_admin', target_entity_type='organization_audience', target_entity_id=audience.audience_id, target_display=audience.name, unit=audience.unit, audience=audience, request=request)
        return Response({'data': self._payload(audience)['assignedAdmins']})

    @action(detail=True, methods=['get', 'post', 'delete'], url_path='members')
    @extend_schema(methods=['GET'], tags=['Tenant - Audiences'], summary='List audience members')
    @extend_schema(methods=['POST'], tags=['Tenant - Audiences'], summary='Add audience members', request=AudienceMemberMutationSerializer)
    @extend_schema(methods=['DELETE'], tags=['Tenant - Audiences'], summary='Remove audience members', request=AudienceMemberMutationSerializer)
    def members(self, request, pk=None):
        audience=self._audience(pk)
        if request.method == 'GET':
            qs=AudienceMember.objects.filter(audience=audience).select_related('user'); q=request.query_params.get('q')
            if q: qs=qs.filter(Q(user__email__icontains=q)|Q(user__first_name__icontains=q))
            if request.query_params.get('status') == 'active': qs=qs.filter(is_active=True)
            page, pagination=paginate_queryset(request, qs.order_by('-joined_at'))
            return Response({'data':[{'id':x.pk,'user':self._user_summary(x.user),'status':'active' if x.is_active else 'removed','joinedAt':x.joined_at} for x in page], 'meta':{'pagination':pagination}})
        require_manage_scope(request.user, audience); ids=request.data.get('user_ids') or [request.data.get('user_id')]
        if not all(ids): raise ValidationError({'user_ids':['Provide user_id or user_ids.']})
        if request.method=='POST': add_members(audience=audience, actor=request.user, user_ids=ids); action='Added audience members'
        else: AudienceMember.objects.filter(audience=audience,user_id__in=ids,is_active=True).update(is_active=False); action='Removed audience members'
        log_tenant_action(organization=self._org(), actor_user=request.user, action=action, action_category='audience_member', target_entity_type='organization_audience', target_entity_id=audience.audience_id, target_display=audience.name, unit=audience.unit, audience=audience, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)
