from rest_framework import serializers

from api.services.reference_data_service import validate_reference_code


class AudienceCreateRequestSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    audience_type = serializers.CharField(max_length=50)
    unit_id = serializers.IntegerField(min_value=1)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    expected_member_count = serializers.IntegerField(required=False, min_value=0, allow_null=True)
    initial_member_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=True
    )
    admin_user_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=True
    )

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Audience name is required.')
        return value

    def validate_audience_type(self, value):
        resolved = validate_reference_code(
            'audience_type', value, return_normalized=True, require_category=True
        )
        if resolved is None:
            raise serializers.ValidationError('Select a valid audience type.')
        return resolved


class AudienceUpdateRequestSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False)
    audience_type = serializers.CharField(max_length=50, required=False)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    expected_member_count = serializers.IntegerField(required=False, min_value=0, allow_null=True)
    status = serializers.ChoiceField(required=False, choices=('active', 'inactive', 'archived'))

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Audience name is required.')
        return value

    def validate_audience_type(self, value):
        resolved = validate_reference_code(
            'audience_type', value, return_normalized=True, require_category=True
        )
        if resolved is None:
            raise serializers.ValidationError('Select a valid audience type.')
        return resolved


class AudienceUserIdsRequestSerializer(serializers.Serializer):
    user_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), allow_empty=False
    )

    def validate_user_ids(self, value):
        return list(dict.fromkeys(value))
