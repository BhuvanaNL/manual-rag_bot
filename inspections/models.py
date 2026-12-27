import uuid
from django.db import models
from django.conf import settings

class Product(models.Model):
    product_id = models.CharField(max_length=64, primary_key=True, help_text="Unique product code, e.g. P-PLATE01")
    name = models.CharField(max_length=255, default="Demonstration metal plate")
    description = models.TextField(blank=True, default="Target 128x128 grayscale surface matrix metal plate specimen.")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['product_id']

    def __str__(self):
        return f"{self.product_id} - {self.name}"


class InspectionBatch(models.Model):
    id = models.CharField(max_length=64, primary_key=True, default=uuid.uuid4, editable=False)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='submitted_batches')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='batches')
    total_files = models.PositiveIntegerField(default=0)
    completed_files = models.PositiveIntegerField(default=0)
    rejected_files = models.PositiveIntegerField(default=0)
    failed_files = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=32,
        choices=[
            ('PENDING', 'Pending'),
            ('PROCESSING', 'Processing'),
            ('COMPLETED', 'Completed'),
            ('COMPLETED_WITH_ERRORS', 'Completed with Errors')
        ],
        default='PENDING'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Batch {str(self.id)[:8]} ({self.completed_files}/{self.total_files})"


class Inspection(models.Model):
    id = models.CharField(max_length=64, primary_key=True, default=uuid.uuid4, editable=False)
    inspection_id = models.CharField(max_length=64, unique=True, db_index=True)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='inspections')
    inspector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='performed_inspections')
    batch = models.ForeignKey(InspectionBatch, on_delete=models.SET_NULL, null=True, blank=True, related_name='items')
    
    # Image storage & audit
    image_file = models.FileField(upload_to='inspections/%Y/%m/%d/', null=True, blank=True)
    original_filename = models.CharField(max_length=255)
    image_hash = models.CharField(max_length=64, db_index=True, help_text="SHA-256 cryptographic checksum")
    width = models.IntegerField(default=128)
    height = models.IntegerField(default=128)
    
    # Inspection lifecycle status
    status = models.CharField(
        max_length=20,
        choices=[
            ('COMPLETED', 'Completed'),
            ('REJECTED', 'Rejected'),
            ('FAILED', 'Failed')
        ],
        default='COMPLETED',
        db_index=True
    )
    rejection_reason = models.TextField(blank=True, default='')

    # AI Model Prediction outputs (Immutable ground truth from AI)
    predicted_class = models.CharField(
        max_length=20,
        choices=[('Normal', 'Normal'), ('Defective', 'Defective')],
        null=True,
        blank=True,
        db_index=True
    )
    confidence = models.FloatField(null=True, blank=True, help_text="Confidence of predicted class [0.0 - 1.0]")
    defect_probability = models.FloatField(null=True, blank=True, help_text="Defect probability from logistic regression")
    model_version = models.CharField(max_length=64, default="BIT-PLATE-CV-1.0")
    decision_threshold = models.FloatField(default=0.50)

    # Features and Defect Localization
    features = models.JSONField(default=dict, blank=True)
    localization = models.JSONField(default=dict, blank=True) # { defects: [{pixel_box, severity, pixel_count}] }
    annotated_image = models.TextField(blank=True, default='', help_text="Base64 Data URI of annotated overlay")
    
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.inspection_id} ({self.predicted_class or self.status})"

    @property
    def has_review(self):
        return hasattr(self, 'review') and self.review is not None


class InspectionReview(models.Model):
    id = models.CharField(max_length=64, primary_key=True, default=uuid.uuid4, editable=False)
    inspection = models.OneToOneField(Inspection, on_delete=models.CASCADE, related_name='review')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='inspection_reviews')
    
    # Review Decision
    decision = models.CharField(
        max_length=20,
        choices=[('CONFIRMED', 'Confirmed'), ('CORRECTED', 'Corrected')],
        db_index=True
    )
    reviewed_class = models.CharField(
        max_length=20,
        choices=[('Normal', 'Normal'), ('Defective', 'Defective')]
    )
    comments = models.TextField(blank=True, default='', help_text="Review rationale or defect notes")

    # Multi-Tier Admin Governance
    admin_approval = models.CharField(
        max_length=20,
        choices=[
            ('PENDING', 'Pending Admin Approval'),
            ('APPROVED', 'Admin Approved'),
            ('REJECTED', 'Admin Rejected')
        ],
        default='PENDING',
        db_index=True
    )
    admin_approver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='admin_governed_reviews'
    )
    admin_notes = models.TextField(blank=True, default='', help_text="Administrator governance rationale")
    admin_decided_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Review on {self.inspection.inspection_id}: {self.decision} -> {self.reviewed_class}"


class AuditLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='system_audit_logs')
    action = models.CharField(max_length=64, db_index=True)
    details = models.JSONField(default=dict, blank=True)
    ip_address = models.CharField(max_length=64, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        u_name = self.user.username if self.user else "System"
        return f"[{self.created_at.strftime('%Y-%m-%d %H:%M:%S')}] {u_name} - {self.action}"


def generate_incident_id():
    import datetime
    date_str = datetime.datetime.now().strftime('%Y%m%d')
    random_str = uuid.uuid4().hex[:6].upper()
    return f"INC-{date_str}-{random_str}"


class QualityIncident(models.Model):
    incident_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        default=generate_incident_id,
        help_text="Unique quality incident reference e.g. INC-20261103-XXXXXX"
    )
    inspection = models.OneToOneField(
        Inspection,
        on_delete=models.CASCADE,
        related_name='incident',
        help_text="One-to-one link ensuring strict 1 inspection = 1 incident"
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name='quality_incidents'
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_incidents'
    )

    # Immutable Inspection Data Snapshot
    original_prediction = models.JSONField(
        default=dict,
        help_text="Immutable prediction snapshot: predicted_class, confidence, defect_probability, model_version, image_reference"
    )
    inspection_details = models.JSONField(
        default=dict,
        help_text="Inspection metadata: submitted_by, inspection_timestamp, batch_reference"
    )

    # AI Quality Incident Content
    summary = models.TextField(
        blank=True,
        default='',
        help_text="Factual summary grounded strictly in the inspection and SOPs"
    )
    suggested_actions = models.JSONField(
        default=list,
        help_text="List of numbered suggested quality actions with verifiable citations"
    )
    sop_sources = models.JSONField(
        default=list,
        blank=True,
        help_text="List of cited SOP sources with passages and page numbers"
    )

    # Evidence Status & Gating
    evidence_status = models.CharField(
        max_length=32,
        choices=[
            ('Sufficient', 'Sufficient'),
            ('Insufficient', 'Insufficient')
        ],
        default='Sufficient',
        db_index=True
    )
    evidence_reason = models.TextField(
        blank=True,
        default='',
        help_text="Explanation when evidence is insufficient or gaps detected"
    )

    # Supervisor Review Workflow
    review_status = models.CharField(
        max_length=32,
        choices=[
            ('Pending', 'Pending'),
            ('Approved for follow-up', 'Approved for follow-up'),
            ('Needs more information', 'Needs more information')
        ],
        default='Pending',
        db_index=True
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_incidents'
    )
    review_comment = models.TextField(
        blank=True,
        default='',
        help_text="Mandatory supervisor rationale or information request notes"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.incident_id} [{self.product_id}] ({self.review_status})"


