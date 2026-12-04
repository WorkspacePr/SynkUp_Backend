from rest_framework import serializers
from api.models import AttendanceRecord, AttendanceSession, OrganizationAudience

class AttendanceCheckInRequestSerializer(serializers.Serializer):
    qr_token=serializers.CharField()

class AttendanceCorrectionRequestSerializer(serializers.Serializer):
    status=serializers.ChoiceField(choices=['PRESENT','LATE'])
    reason=serializers.CharField()

class SessionSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source='session_id', read_only=True)
    audience_id = serializers.PrimaryKeyRelatedField(source='audience', queryset=OrganizationAudience.objects.all(), write_only=True)
    audience = serializers.SerializerMethodField(read_only=True)
    unit = serializers.SerializerMethodField(read_only=True)
    created_by = serializers.SerializerMethodField(read_only=True)
    display_status = serializers.SerializerMethodField()
    actions = serializers.SerializerMethodField(read_only=True)
    present = serializers.SerializerMethodField(read_only=True)
    eligible = serializers.SerializerMethodField(read_only=True)
    flags = serializers.SerializerMethodField(read_only=True)
    class Meta:
        model = AttendanceSession
        fields = ('id','organization','unit','audience','audience_id','created_by','name','scheduled_date','scheduled_start_at','scheduled_end_at','actual_started_at','actual_ended_at','late_allowance_minutes','eligibility_rule','qr_refresh_interval_seconds','status','is_archived','locked_at','version','cancellation_reason','created_at','updated_at','display_status','actions','present','eligible','flags')
        read_only_fields = ('organization','actual_started_at','actual_ended_at','status','is_archived','locked_at','version','cancellation_reason','created_at','updated_at')
        extra_kwargs = {'scheduled_date':{'required':True},'scheduled_start_at':{'required':True},'scheduled_end_at':{'required':True},'late_allowance_minutes':{'required':True},'eligibility_rule':{'required':True},'qr_refresh_interval_seconds':{'required':True},'name':{'required':True}}
    def get_audience(self,obj) -> dict: return {'id':obj.audience_id,'name':obj.audience.name}
    def get_unit(self,obj) -> dict: return {'id':obj.unit_id,'name':obj.unit.name}
    def get_created_by(self,obj) -> dict: return {'id':obj.created_by_id,'display_name':(' '.join(filter(None,[obj.created_by.first_name,obj.created_by.last_name])).strip() or obj.created_by.username)}
    def get_display_status(self,obj) -> str:
        from django.utils import timezone
        return obj.display_status(timezone.now())
    def get_actions(self,obj) -> dict:
        from api.services.session_service import available_actions
        request=self.context.get('request'); return available_actions(request,obj) if request else {}
    def get_present(self,obj) -> int:
        return obj.records.filter(status__in=[AttendanceRecord.PRESENT,AttendanceRecord.LATE]).count()
    def get_eligible(self,obj) -> int:
        from api.models import AudienceMember
        return AudienceMember.objects.filter(audience_id=obj.audience_id,is_active=True).count()
    def get_flags(self,obj) -> int:
        return obj.records.filter(correction_reason__isnull=False).exclude(correction_reason='').count()
    def validate(self,attrs):
        from api.services.session_service import SessionAPIError
        instance=self.instance; audience=attrs.get('audience',getattr(instance,'audience',None)); request=self.context['request']
        if not audience or audience.organization_id!=request.organization.organization_id: raise SessionAPIError('SESSION_PERMISSION_DENIED','The requested audience is unavailable.',403)
        if audience.is_archived or not audience.is_active: raise SessionAPIError('AUDIENCE_INACTIVE','The audience is inactive.',409)
        start=attrs.get('scheduled_start_at',getattr(instance,'scheduled_start_at',None)); end=attrs.get('scheduled_end_at',getattr(instance,'scheduled_end_at',None))
        if start and end and end<=start: raise serializers.ValidationError({'scheduled_end_at':'End must be after start.'})
        rule=attrs.get('eligibility_rule',getattr(instance,'eligibility_rule',None))
        if not isinstance(rule,dict) or rule.get('type')!='audience_members': raise serializers.ValidationError({'eligibility_rule':'MVP supports only audience_members.'})
        return attrs

class AttendanceRecordSerializer(serializers.ModelSerializer):
    id=serializers.UUIDField(source='record_id',read_only=True); user=serializers.SerializerMethodField(); effective_status=serializers.SerializerMethodField()
    class Meta:
        model=AttendanceRecord; fields=('id','user','status','effective_status','recorded_at_server','validation_result','creation_source','corrected_status','corrected_at')
    def get_user(self,obj) -> dict:
        membership=obj.user.organization_memberships.filter(organization=obj.organization).first(); return {'id':obj.user_id,'display_name':getattr(membership,'display_name',None) or (' '.join(filter(None,[obj.user.first_name,obj.user.last_name])).strip() or obj.user.username)}
    def get_effective_status(self,obj) -> str: return obj.corrected_status or obj.status
