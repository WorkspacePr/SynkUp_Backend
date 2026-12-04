from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.audience_management_serializers import (
    AudienceCreateRequestSerializer,
    AudienceUpdateRequestSerializer,
    AudienceUserIdsRequestSerializer,
)
from api.docs.v1_audience_management_docs import (
    add_audience_admins_docs,
    add_audience_members_docs,
    create_v1_audience_docs,
    delete_audience_admin_docs,
    delete_audience_member_docs,
    eligible_audience_users_docs,
    list_audience_admins_docs,
    list_audience_members_docs,
    list_v1_audiences_docs,
    retrieve_v1_audience_docs,
    update_v1_audience_docs,
)
from api.models import (
    AudienceMember,
    OrganizationAudience,
    OrganizationRole,
    OrganizationUserIdentifier,
    OrganizationUserRole,
    OrganizationUsers,
    Unit,
)
from api.permissions import TENANT_AUDIENCE_ADMIN, TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN
from api.services.audit_service import log_tenant_action
from api.services.audience_management_service import (
    assign_admins_idempotently,
    assign_members_idempotently,
    audience_admin_can_manage_members,
    audience_status,
    require_manage_scope,
    require_member_manage_scope,
    validate_unit_user_ids,
)
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise
from api.services.tenant_context_service import require_tenant_context
from api.services.tenant_scope_service import (
    audience_is_in_scope,
    permitted_audience_ids,
    resolve_tenant_scope,
    unit_is_in_scope,
)


class AudienceAssignmentConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = 'assignment_conflict'


class AudiencePageNumberPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


def _full_name(user, membership=None):
    return (
        getattr(membership, 'display_name', None)
        or ' '.join(filter(None, [user.first_name, user.last_name])).strip()
        or user.username
        or user.email
    )


def _user_payload(user, membership=None, identifier=None):
    return {
        'id': user.user_id,
        'full_name': _full_name(user, membership),
        'email': getattr(membership, 'contact_email', None) or user.email,
        'matric_or_staff_id': identifier,
    }


class V1AudienceViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = AudiencePageNumberPagination

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)
        self.tenant_scope = resolve_tenant_scope(request)
        if not (self.tenant_scope.is_super_admin or self.tenant_scope.is_unit_admin or self.tenant_scope.is_audience_admin):
            raise PermissionDenied('Audience management access is required.')

    def _base_queryset(self):
        return OrganizationAudience.objects.filter(
            organization=self.tenant_scope.organization,
            audience_id__in=permitted_audience_ids(self.tenant_scope),
        ).select_related('unit')

    def _audience(self, pk):
        try:
            audience_id = int(pk)
        except (TypeError, ValueError):
            raise NotFound('Audience was not found in your allowed scope.')
        audience = self._base_queryset().filter(audience_id=audience_id).first()
        if audience is None:
            raise NotFound('Audience was not found in your allowed scope.')
        return audience

    def _can_manage_audience(self, audience):
        return self.tenant_scope.is_super_admin or (
            self.tenant_scope.is_unit_admin and audience.unit_id in self.tenant_scope.unit_ids
        )

    def _can_manage_members(self, audience):
        return self._can_manage_audience(audience) or audience_admin_can_manage_members(
            self.request.user, audience
        )

    def _detail_payload(self, audience):
        memberships = {
            row.user_id: row
            for row in OrganizationUsers.objects.filter(
                organization=audience.organization,
                user_id__in=OrganizationUserRole.objects.filter(
                    organization=audience.organization,
                    audience=audience,
                    role__name=TENANT_AUDIENCE_ADMIN,
                ).values_list('user_id', flat=True),
            ).select_related('user')
        }
        admins = [
            _user_payload(membership.user, membership)
            for membership in sorted(
                memberships.values(), key=lambda row: _full_name(row.user, row).lower()
            )
        ]
        return {
            'id': audience.audience_id,
            'name': audience.name,
            'audience_type': audience.audience_type,
            'description': audience.description or '',
            'status': audience_status(audience),
            'unit': {'id': audience.unit_id, 'name': audience.unit.name},
            'member_count': AudienceMember.objects.filter(audience=audience, is_active=True).count(),
            'expected_member_count': audience.expected_member_count,
            'admins': admins,
            'available_actions': {
                'can_edit': self._can_manage_audience(audience) and not audience.is_archived,
                'can_archive': self._can_manage_audience(audience) and not audience.is_archived,
                'can_manage_members': self._can_manage_members(audience) and not audience.is_archived,
                'can_manage_admins': self._can_manage_audience(audience) and not audience.is_archived,
            },
            'created_at': audience.created_at,
            'updated_at': audience.updated_at,
        }

    @list_v1_audiences_docs
    def list(self, request):
        queryset = self._base_queryset()
        search = (request.query_params.get('search') or '').strip()
        if search:
            queryset = queryset.filter(Q(name__icontains=search) | Q(description__icontains=search))
        if request.query_params.get('unit_id'):
            try:
                unit_id = int(request.query_params['unit_id'])
            except (TypeError, ValueError):
                raise ValidationError({'unit_id': ['Enter a valid unit ID.']})
            if not unit_is_in_scope(self.tenant_scope, Unit.objects.filter(
                organization=self.tenant_scope.organization, unit_id=unit_id
            ).first()):
                raise PermissionDenied('The requested unit is outside your allowed scope.')
            queryset = queryset.filter(unit_id=unit_id)
        if request.query_params.get('status'):
            wanted = request.query_params['status']
            if wanted not in {'active', 'inactive', 'archived'}:
                raise ValidationError({'status': ['Use active, inactive, or archived.']})
            queryset = queryset.filter(is_archived=True) if wanted == 'archived' else queryset.filter(
                is_archived=False, is_active=(wanted == 'active')
            )
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset.order_by('name', 'audience_id'), request, view=self)
        return paginator.get_paginated_response([self._detail_payload(item) for item in page])

    @retrieve_v1_audience_docs
    def retrieve(self, request, pk=None):
        return Response(self._detail_payload(self._audience(pk)))

    @transaction.atomic
    @create_v1_audience_docs
    def create(self, request):
        if not (self.tenant_scope.is_super_admin or self.tenant_scope.is_unit_admin):
            raise PermissionDenied('Audience Admins cannot create audiences.')
        serializer = AudienceCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        unit = Unit.objects.filter(
            organization=self.tenant_scope.organization,
            unit_id=values['unit_id'],
        ).first()
        if unit is None:
            raise ValidationError({'unit_id': ['Select a valid unit in the active organization.']})
        if not unit_is_in_scope(self.tenant_scope, unit):
            raise PermissionDenied('You may create audiences only in your assigned units.')

        member_ids = values.get('initial_member_ids', [])
        admin_ids = values.get('admin_user_ids', [])
        validate_unit_user_ids(
            organization=self.tenant_scope.organization,
            unit=unit,
            user_ids=member_ids,
            field_name='initial_member_ids',
        )
        validate_unit_user_ids(
            organization=self.tenant_scope.organization,
            unit=unit,
            user_ids=admin_ids,
            field_name='admin_user_ids',
        )
        if OrganizationAudience.objects.filter(
            organization=self.tenant_scope.organization,
            unit=unit,
            name__iexact=values['name'],
        ).exists():
            raise ValidationError({'name': ['An audience with this name already exists in the selected unit.']})

        enforce_plan_limit_or_raise(
            self.tenant_scope.organization,
            'create_audience',
            user=request.user,
            request=request,
            metadata={'unit_id': unit.unit_id},
        )
        try:
            audience = OrganizationAudience.objects.create(
                organization=self.tenant_scope.organization,
                unit=unit,
                name=values['name'],
                audience_type=values['audience_type'],
                description=values.get('description') or '',
                expected_member_count=values.get('expected_member_count'),
            )
            if member_ids:
                assign_members_idempotently(
                    audience=audience, actor=request.user, user_ids=member_ids
                )
            if admin_ids:
                assign_admins_idempotently(
                    audience=audience, actor=request.user, user_ids=admin_ids
                )
        except IntegrityError:
            raise ValidationError({'name': ['An audience with this name already exists in the selected unit.']})
        log_tenant_action(
            organization=audience.organization, actor_user=request.user,
            action='Created audience', action_category='audience',
            target_entity_type='organization_audience', target_entity_id=audience.audience_id,
            target_display=audience.name, unit=audience.unit, audience=audience, request=request,
        )
        return Response(self._detail_payload(audience), status=status.HTTP_201_CREATED)

    @transaction.atomic
    @update_v1_audience_docs
    def partial_update(self, request, pk=None):
        audience = self._audience(pk)
        require_manage_scope(request.user, audience)
        serializer = AudienceUpdateRequestSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        if audience.is_archived and values.get('status') != 'active':
            raise AudienceAssignmentConflict('Archived audiences only accept reactivation.')
        if 'name' in values and OrganizationAudience.objects.filter(
            organization=audience.organization,
            unit=audience.unit,
            name__iexact=values['name'],
        ).exclude(audience_id=audience.audience_id).exists():
            raise ValidationError({'name': ['An audience with this name already exists in the selected unit.']})
        for field in ('name', 'audience_type', 'description', 'expected_member_count'):
            if field in values:
                setattr(audience, field, values[field])
        if 'status' in values:
            audience.is_archived = values['status'] == 'archived'
            audience.is_active = values['status'] == 'active'
        audience.save()
        log_tenant_action(
            organization=audience.organization, actor_user=request.user,
            action='Updated audience', action_category='audience',
            target_entity_type='organization_audience', target_entity_id=audience.audience_id,
            target_display=audience.name, unit=audience.unit, audience=audience, request=request,
        )
        return Response(self._detail_payload(audience))

    @action(detail=True, methods=['get', 'post'], url_path='members')
    @list_audience_members_docs
    @add_audience_members_docs
    def members(self, request, pk=None):
        audience = self._audience(pk)
        if request.method == 'POST':
            serializer = AudienceUserIdsRequestSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            try:
                result = assign_members_idempotently(
                    audience=audience,
                    actor=request.user,
                    user_ids=serializer.validated_data['user_ids'],
                )
            except ValidationError as exc:
                if 'status' in exc.detail:
                    raise AudienceAssignmentConflict(exc.detail)
                raise
            return Response(result)

        memberships = OrganizationUsers.objects.filter(
            organization=audience.organization,
            unit=audience.unit,
            user_id__in=AudienceMember.objects.filter(
                audience=audience, is_active=True
            ).values_list('user_id', flat=True),
        ).select_related('user').order_by('display_name', 'user__first_name', 'user_id')
        search = (request.query_params.get('search') or '').strip()
        if search:
            memberships = memberships.filter(
                Q(display_name__icontains=search) | Q(contact_email__icontains=search)
                | Q(user__first_name__icontains=search) | Q(user__last_name__icontains=search)
                | Q(user__email__icontains=search)
            )
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(memberships, request, view=self)
        return paginator.get_paginated_response([
            _user_payload(row.user, row) for row in page
        ])

    @action(detail=True, methods=['delete'], url_path=r'members/(?P<user_id>[^/.]+)')
    @delete_audience_member_docs
    @transaction.atomic
    def remove_member(self, request, pk=None, user_id=None):
        audience = self._audience(pk)
        require_member_manage_scope(request.user, audience)
        if audience.is_archived:
            raise AudienceAssignmentConflict('Archived audiences cannot be changed.')
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            raise NotFound('Active audience member was not found.')
        updated = AudienceMember.objects.filter(
            audience=audience, user_id=user_id, is_active=True
        ).update(is_active=False)
        if not updated:
            raise NotFound('Active audience member was not found.')
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['get', 'post'], url_path='admins')
    @list_audience_admins_docs
    @add_audience_admins_docs
    def admins(self, request, pk=None):
        audience = self._audience(pk)
        if request.method == 'POST':
            serializer = AudienceUserIdsRequestSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            try:
                result = assign_admins_idempotently(
                    audience=audience,
                    actor=request.user,
                    user_ids=serializer.validated_data['user_ids'],
                )
            except ValidationError as exc:
                if 'status' in exc.detail:
                    raise AudienceAssignmentConflict(exc.detail)
                raise
            return Response(result)
        memberships = OrganizationUsers.objects.filter(
            organization=audience.organization,
            user_id__in=OrganizationUserRole.objects.filter(
                organization=audience.organization,
                audience=audience,
                role__name=TENANT_AUDIENCE_ADMIN,
            ).values_list('user_id', flat=True),
        ).select_related('user').order_by('display_name', 'user__first_name', 'user_id')
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(memberships, request, view=self)
        return paginator.get_paginated_response([_user_payload(row.user, row) for row in page])

    @action(detail=True, methods=['delete'], url_path=r'admins/(?P<user_id>[^/.]+)')
    @delete_audience_admin_docs
    @transaction.atomic
    def remove_admin(self, request, pk=None, user_id=None):
        audience = self._audience(pk)
        require_manage_scope(request.user, audience)
        if audience.is_archived:
            raise AudienceAssignmentConflict('Archived audiences cannot be changed.')
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            raise NotFound('Audience Admin assignment was not found.')
        deleted, _ = OrganizationUserRole.objects.filter(
            organization=audience.organization,
            audience=audience,
            user_id=user_id,
            role__name=TENANT_AUDIENCE_ADMIN,
        ).delete()
        if not deleted:
            raise NotFound('Audience Admin assignment was not found.')
        return Response(status=status.HTTP_204_NO_CONTENT)


class AudienceEligibleUsersView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = AudiencePageNumberPagination

    @eligible_audience_users_docs
    def get(self, request, unit_id):
        require_tenant_context(request)
        scope = resolve_tenant_scope(request)
        unit = Unit.objects.filter(organization=scope.organization, unit_id=unit_id).first()
        if unit is None:
            raise NotFound('Unit was not found in the active organization.')

        assignment_type = request.query_params.get('assignment_type', 'member')
        if assignment_type not in {'member', 'admin'}:
            raise ValidationError({'assignment_type': ['Use member or admin.']})
        audience = None
        audience_id = request.query_params.get('audience_id')
        if audience_id:
            audience = OrganizationAudience.objects.filter(
                organization=scope.organization,
                unit=unit,
                audience_id=audience_id,
            ).first()
            if audience is None or not audience_is_in_scope(scope, audience):
                raise NotFound('Audience was not found in your allowed scope.')

        allowed = unit_is_in_scope(scope, unit)
        if not allowed and audience and assignment_type == 'member':
            allowed = audience_admin_can_manage_members(request.user, audience)
        if not allowed:
            raise PermissionDenied('The requested unit is outside your allowed scope.')
        if assignment_type == 'admin' and not (scope.is_super_admin or scope.is_unit_admin):
            raise PermissionDenied('Audience Admins cannot assign Audience Admins.')

        status_filter = request.query_params.get('status', 'active')
        if status_filter != 'active':
            raise ValidationError({'status': ['Only active users are eligible for assignment.']})
        exclude_value = request.query_params.get('exclude_assigned', 'false').lower()
        if exclude_value not in {'true', 'false'}:
            raise ValidationError({'exclude_assigned': ['Use true or false.']})

        from api.services.user_management_service import visible_memberships
        memberships = visible_memberships(request.user, scope.organization).filter(
            unit=unit,
            membership_status='active',
            access_status='active',
            is_active=True,
        ).select_related('user', 'unit')
        search = (request.query_params.get('search') or '').strip()
        if search:
            memberships = memberships.filter(
                Q(display_name__icontains=search) | Q(contact_email__icontains=search)
                | Q(user__first_name__icontains=search) | Q(user__last_name__icontains=search)
                | Q(user__email__icontains=search)
                | Q(user__organization_identifiers__organization=scope.organization,
                    user__organization_identifiers__identifier_value__icontains=search,
                    user__organization_identifiers__is_active=True)
            ).distinct()
        if audience and exclude_value == 'true':
            if assignment_type == 'member':
                memberships = memberships.exclude(user_id__in=AudienceMember.objects.filter(
                    audience=audience, is_active=True
                ).values_list('user_id', flat=True))
            else:
                memberships = memberships.exclude(user_id__in=OrganizationUserRole.objects.filter(
                    organization=scope.organization,
                    audience=audience,
                    role__name=TENANT_AUDIENCE_ADMIN,
                ).values_list('user_id', flat=True))

        memberships = memberships.order_by('display_name', 'user__first_name', 'user_id')
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(memberships, request, view=self)
        user_ids = [row.user_id for row in page]
        identifier_rows = OrganizationUserIdentifier.objects.filter(
            organization=scope.organization,
            user_id__in=user_ids,
            is_active=True,
        ).order_by('-is_primary', 'created_at').values_list('user_id', 'identifier_value')
        identifiers = {}
        for identifier_user_id, identifier_value in identifier_rows:
            identifiers.setdefault(identifier_user_id, identifier_value)
        audience_rows = AudienceMember.objects.filter(
            user_id__in=user_ids,
            is_active=True,
            audience__organization=scope.organization,
            audience_id__in=permitted_audience_ids(scope),
        ).select_related('audience')
        audiences_by_user = {user_id: [] for user_id in user_ids}
        for item in audience_rows:
            audiences_by_user[item.user_id].append({
                'id': item.audience_id,
                'name': item.audience.name,
            })
        role_rows = OrganizationUserRole.objects.filter(
            organization=scope.organization, user_id__in=user_ids
        ).select_related('role')
        roles_by_user = {user_id: set() for user_id in user_ids}
        for row in role_rows:
            roles_by_user[row.user_id].add(row.role.name)
        role_priority = [TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN, TENANT_AUDIENCE_ADMIN]
        results = []
        for membership in page:
            role_name = next((name for name in role_priority if name in roles_by_user[membership.user_id]), 'user')
            results.append({
                **_user_payload(membership.user, membership, identifiers.get(membership.user_id)),
                'unit': {'id': unit.unit_id, 'name': unit.name},
                'role': role_name.lower().replace(' ', '_'),
                'status': 'active',
                'audiences': audiences_by_user[membership.user_id],
            })
        return paginator.get_paginated_response(results)
