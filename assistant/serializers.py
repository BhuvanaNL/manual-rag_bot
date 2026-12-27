from rest_framework import serializers
from assistant.models import QuestionLog
from manuals.models import Machine

class AskQuestionInputSerializer(serializers.Serializer):
    machine_id = serializers.CharField(max_length=64, required=True)
    question = serializers.CharField(
        min_length=1,
        max_length=1000,
        required=True,
        error_messages={
            'blank': 'Please enter a maintenance question.',
            'max_length': 'Question cannot exceed 1,000 characters.'
        }
    )

    def validate_machine_id(self, value):
        val = value.strip()
        if not Machine.objects.filter(machine_id=val).exists():
            raise serializers.ValidationError(f"Machine '{val}' is not registered in MANUVAULT.")
        return val


class QuestionLogSerializer(serializers.ModelSerializer):
    machine_id = serializers.CharField(source='machine.machine_id', read_only=True)
    machine_name = serializers.CharField(source='machine.name', read_only=True)
    user_username = serializers.CharField(source='user.username', read_only=True, default='Anonymous')
    created_at_display = serializers.DateTimeField(source='created_at', format='%Y-%m-%d %H:%M:%S', read_only=True)

    class Meta:
        model = QuestionLog
        fields = [
            'id', 'user_username', 'machine_id', 'machine_name',
            'question', 'answer', 'status', 'evidence_level',
            'multi_source', 'action_card', 'sources', 'top_similarity',
            'degraded_mode', 'latency_ms', 'created_at', 'created_at_display'
        ]

