from rest_framework import serializers
from accounts.models import User, LoginAudit

class UserSignupSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=6)
    role = serializers.ChoiceField(choices=['ADMIN', 'ENGINEER', 'SUPERVISOR'], default='ENGINEER')
    face_descriptor = serializers.ListField(
        child=serializers.FloatField(),
        min_length=128,
        max_length=128,
        required=True
    )
    face_snapshot = serializers.CharField(required=False, allow_blank=True)

class UserListSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    has_face = serializers.SerializerMethodField()
    is_locked = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'username', 'full_name', 'email', 'role',
            'has_face', 'face_enrolled_at', 'pin_prefix',
            'pin_created_at', 'failed_pin_attempts', 'is_locked', 'locked_until'
        ]

    def get_full_name(self, obj):
        name = f"{obj.first_name} {obj.last_name}".strip()
        return name if name else obj.username

    def get_has_face(self, obj):
        return bool(obj.face_descriptor and len(obj.face_descriptor) == 128)

    def get_is_locked(self, obj):
        return obj.is_locked_out()

class LoginAuditSerializer(serializers.ModelSerializer):
    timestamp_display = serializers.DateTimeField(source='timestamp', format='%Y-%m-%d %H:%M:%S', read_only=True)

    class Meta:
        model = LoginAudit
        fields = [
            'id', 'attempted_username', 'method', 'success',
            'distance', 'ip', 'user_agent', 'timestamp', 'timestamp_display'
        ]

