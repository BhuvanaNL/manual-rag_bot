from django.contrib import admin
from assistant.models import QuestionLog

@admin.register(QuestionLog)
class QuestionLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'machine', 'user', 'status', 'evidence_level', 'multi_source', 'top_similarity', 'latency_ms')
    list_filter = ('machine', 'status', 'evidence_level', 'multi_source', 'degraded_mode')
    search_fields = ('question', 'answer')
    readonly_fields = [f.name for f in QuestionLog._meta.fields]

