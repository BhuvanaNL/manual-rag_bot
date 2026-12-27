from django.db import models
from django.conf import settings
from manuals.models import Machine

class QuestionStatus(models.TextChoices):
    ANSWERED = 'ANSWERED', 'Answered'
    INSUFFICIENT_EVIDENCE = 'INSUFFICIENT_EVIDENCE', 'Insufficient Evidence'

class EvidenceLevel(models.TextChoices):
    STRONG = 'STRONG', 'Strong'
    PARTIAL = 'PARTIAL', 'Partial'
    NONE = 'NONE', 'None'

class QuestionLog(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='question_logs'
    )
    machine = models.ForeignKey(
        Machine,
        on_delete=models.CASCADE,
        related_name='question_logs'
    )
    question = models.TextField()
    answer = models.TextField()
    status = models.CharField(
        max_length=32,
        choices=QuestionStatus.choices,
        default=QuestionStatus.ANSWERED
    )
    evidence_level = models.CharField(
        max_length=32,
        choices=EvidenceLevel.choices,
        default=EvidenceLevel.NONE
    )
    multi_source = models.BooleanField(
        default=False,
        help_text="True if answer required information across multiple distinct manuals"
    )
    action_card = models.JSONField(
        null=True,
        blank=True,
        help_text="Structured maintenance task card (steps, warnings, limits, frequency)"
    )
    sources = models.JSONField(
        default=list,
        help_text="Verified database sources citing document, revision, page number, passage, and URL"
    )
    top_similarity = models.FloatField(default=0.0)
    degraded_mode = models.BooleanField(
        default=False,
        help_text="True if external LLM failed and answer was produced via extractive fallback"
    )
    latency_ms = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['machine', 'status']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {self.machine.machine_id} - {self.question[:40]}... ({self.status})"

