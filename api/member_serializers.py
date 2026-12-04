from rest_framework import serializers


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError('Expected an object.')
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: 'Unsupported field.' for key in unknown})
        return super().to_internal_value(data)


class MemberScanSerializer(StrictSerializer):
    payload = serializers.CharField(max_length=8192, trim_whitespace=False)

    def validate_payload(self, value):
        if not isinstance(self.initial_data.get('payload'), str) or value.count('.') != 2:
            raise serializers.ValidationError('Expected a signed QR payload.')
        return value


class MemberPreferenceSerializer(StrictSerializer):
    session_alerts_enabled = serializers.BooleanField()

    def validate_session_alerts_enabled(self, value):
        if type(self.initial_data['session_alerts_enabled']) is not bool:
            raise serializers.ValidationError('Expected a boolean.')
        return value


class MemberRecordSerializer(serializers.Serializer):
    id = serializers.CharField()
    sessionId = serializers.CharField()
    sessionName = serializers.CharField()
    audience = serializers.CharField()
    confirmedAt = serializers.DateTimeField(allow_null=True)
    status = serializers.ChoiceField(choices=['Present', 'Late', 'Absent'])
    manager = serializers.CharField()
    organisation = serializers.CharField()


class MemberSessionSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    audience = serializers.CharField()
    manager = serializers.CharField()
    startsAt = serializers.DateTimeField()
    endsAt = serializers.DateTimeField()
    display_status = serializers.CharField(read_only=True)
    state = serializers.ChoiceField(choices=['upcoming', 'active', 'ended', 'cancelled'])
    canMarkAttendance = serializers.BooleanField()
    attendanceRecordId = serializers.CharField(allow_null=True)


class MemberQuerySerializer(serializers.Serializer):
    search = serializers.CharField(required=False)
    status = serializers.ChoiceField(choices=['Present', 'Late', 'Absent'], required=False)
    state = serializers.ChoiceField(choices=['upcoming', 'active', 'ended', 'cancelled'], required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=20)


class MemberHistoryQuerySerializer(MemberQuerySerializer):
    state = None


class MemberSessionsQuerySerializer(MemberQuerySerializer):
    search = None
    status = None
