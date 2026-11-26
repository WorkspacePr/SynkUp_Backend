"""Validation for personal tenant account settings."""
from collections.abc import Mapping

from rest_framework import serializers

from api.models import Users


class StrictNameField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail('invalid')
        return super().to_internal_value(data)


class AccountProfileUpdateSerializer(serializers.Serializer):
    first_name = StrictNameField(required=False, max_length=min(150, Users._meta.get_field('first_name').max_length))
    last_name = StrictNameField(required=False, max_length=min(150, Users._meta.get_field('last_name').max_length))

    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            return super().to_internal_value(data)
        unknown = set(data) - set(self.fields)
        errors = {field: ['Unknown field.'] for field in unknown}
        try:
            validated = super().to_internal_value(data)
        except serializers.ValidationError as exc:
            errors.update(exc.detail)
            validated = {}
        if errors:
            raise serializers.ValidationError(errors)
        if not validated:
            raise serializers.ValidationError({'non_field_errors': ['At least one of first_name or last_name is required.']})
        return validated

