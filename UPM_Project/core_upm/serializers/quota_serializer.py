from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework import serializers

from core_upm.models import QuotaAudit, QuotaPolicy, Role


class QuotaLimitsSerializer(serializers.Serializer):
    max_requests = serializers.IntegerField(min_value=0, allow_null=True)
    max_input_tokens = serializers.IntegerField(min_value=0, max_value=2**63 - 1, allow_null=True)
    max_output_tokens = serializers.IntegerField(min_value=0, max_value=2**63 - 1, allow_null=True)

    def validate_max_requests(self, value):
        maximum = min(settings.QUOTA_MAX_REQUESTS, 2**31 - 1)
        if value is not None and value > maximum:
            raise serializers.ValidationError(f"Ensure this value is less than or equal to {maximum}.")
        return value


class QuotaPolicyCreateSerializer(QuotaLimitsSerializer):
    scope_type = serializers.ChoiceField(choices=QuotaPolicy.Scope.choices)
    scope_value = serializers.CharField(max_length=64, allow_null=True, required=False)

    def get_fields(self):
        fields = super().get_fields()
        for field in ("max_requests", "max_input_tokens", "max_output_tokens"):
            fields[field].default = None
            fields[field].required = False
        return fields

    def validate(self, attrs):
        scope = attrs["scope_type"]
        value = attrs.get("scope_value")
        if scope == QuotaPolicy.Scope.GLOBAL:
            if value is not None:
                raise serializers.ValidationError({"scope_value": "Global policies require a null scope value."})
        elif scope == QuotaPolicy.Scope.USER:
            if not value or not value.isascii() or not value.isdecimal():
                raise serializers.ValidationError({"scope_value": "Enter an existing UPM user ID."})
            user_id = int(value)
            if user_id > 2**63 - 1 or not get_user_model().objects.filter(pk=user_id).exists():
                raise serializers.ValidationError({"scope_value": "Enter an existing UPM user ID."})
            attrs["scope_value"] = str(user_id)
        else:
            role_type = value.upper() if value else ""
            if not Role.objects.filter(role_type=role_type).exists():
                raise serializers.ValidationError({"scope_value": "Enter an existing UPM role type."})
            attrs["scope_value"] = role_type
        return attrs


class QuotaPolicySerializer(serializers.ModelSerializer):
    scope_value = serializers.SerializerMethodField()

    def get_scope_value(self, policy):
        return policy.scope_value or None

    class Meta:
        model = QuotaPolicy
        fields = (
            "id", "scope_type", "scope_value", "max_requests", "max_input_tokens",
            "max_output_tokens", "window_type", "active", "created_by", "created_at", "updated_at",
        )


class QuotaAuditSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuotaAudit
        fields = ("id", "policy_id", "actor_id", "action", "before", "after", "created_at")
