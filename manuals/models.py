from django.db import models
from django.conf import settings

class RevisionLabel(models.TextChoices):
    CURRENT = 'CURRENT', 'Current'
    ARCHIVED = 'ARCHIVED', 'Archived'
    UNSPECIFIED = 'UNSPECIFIED', 'Unspecified'

class IndexStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    INDEXING = 'INDEXING', 'Indexing'
    INDEXED = 'INDEXED', 'Indexed'
    FAILED = 'FAILED', 'Failed'

class Machine(models.Model):
    machine_id = models.CharField(max_length=64, unique=True, help_text="Unique machine code, e.g. M-HP200")
    name = models.CharField(max_length=128, help_text="Human-readable machine name, e.g. HP-200")
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['machine_id']

    def __str__(self):
        return f"{self.machine_id} - {self.name}"


class Document(models.Model):
    document_id = models.CharField(max_length=128, unique=True, help_text="Unique manual code, e.g. HP-OPS-01")
    machine = models.ForeignKey(Machine, on_delete=models.CASCADE, related_name='documents')
    title = models.CharField(max_length=255)
    model = models.CharField(max_length=128, blank=True)
    revision = models.CharField(max_length=32, default="1.0")
    revision_label = models.CharField(
        max_length=32,
        choices=RevisionLabel.choices,
        default=RevisionLabel.UNSPECIFIED,
        help_text="Administrative label indicating lifecycle state"
    )
    file = models.FileField(upload_to='manuals_pdfs/')
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_documents'
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    index_status = models.CharField(max_length=32, choices=IndexStatus.choices, default=IndexStatus.PENDING)
    index_error = models.TextField(blank=True)
    page_count = models.IntegerField(default=0)
    passage_count = models.IntegerField(default=0)
    ingestion_warnings = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['document_id']

    def __str__(self):
        return f"{self.document_id} (Rev {self.revision}) - {self.title}"


# Optional pgvector support
try:
    from pgvector.django import VectorField
    HAS_PGVECTOR = True
except ImportError:
    HAS_PGVECTOR = False

class Passage(models.Model):
    document_ref = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='passages')
    machine_ref = models.ForeignKey(Machine, on_delete=models.CASCADE, related_name='passages')
    # Denormalized char fields for ultra-fast query-level filtering
    machine_id = models.CharField(max_length=64, db_index=True)
    document_id = models.CharField(max_length=128, db_index=True)
    revision = models.CharField(max_length=32)
    page_number = models.IntegerField(help_text="1-based PDF page number")
    chunk_index = models.IntegerField(help_text="Sequential chunk index within document")
    text = models.TextField()

    # Universal embedding storage in JSON format (works with SQLite, PostgreSQL, JSON backend)
    embedding_json = models.JSONField(default=list, help_text="Stored list of float vector values")

    # Native pgvector field when available
    if HAS_PGVECTOR:
        embedding = VectorField(dimensions=getattr(settings, 'EMBEDDING_DIM', 384), null=True, blank=True)

    @property
    def document(self):
        return self.document_ref

    @property
    def machine(self):
        return self.machine_ref

    class Meta:
        indexes = [
            models.Index(fields=['machine_id']),
            models.Index(fields=['document_id']),
            models.Index(fields=['machine_id', 'page_number']),
        ]
        ordering = ['document_id', 'chunk_index']

    def __str__(self):
        return f"Passage {self.document_id} p.{self.page_number} (#{self.chunk_index})"
