from rest_framework import serializers
from inspections.models import Product, Inspection, InspectionBatch, InspectionReview, AuditLog, QualityIncident

class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ['product_id', 'name', 'description', 'is_active', 'created_at']


class InspectionReviewSerializer(serializers.ModelSerializer):
    reviewer_username = serializers.CharField(source='reviewer.username', read_only=True)
    admin_approver_username = serializers.CharField(source='admin_approver.username', read_only=True)

    class Meta:
        model = InspectionReview
        fields = [
            'id', 'inspection', 'decision', 'reviewed_class', 'comments',
            'admin_approval', 'admin_notes', 'admin_decided_at', 'created_at',
            'reviewer_username', 'admin_approver_username'
        ]


class InspectionSerializer(serializers.ModelSerializer):
    inspector_username = serializers.CharField(source='inspector.username', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)
    review = InspectionReviewSerializer(read_only=True)

    class Meta:
        model = Inspection
        fields = [
            'id', 'inspection_id', 'product', 'product_name', 'inspector_username',
            'batch', 'image_file', 'original_filename', 'image_hash', 'width', 'height',
            'status', 'rejection_reason', 'predicted_class', 'confidence',
            'defect_probability', 'model_version', 'decision_threshold',
            'features', 'localization', 'annotated_image', 'review', 'created_at'
        ]


class InspectionBatchSerializer(serializers.ModelSerializer):
    submitted_by_username = serializers.CharField(source='submitted_by.username', read_only=True)

    class Meta:
        model = InspectionBatch
        fields = [
            'id', 'submitted_by_username', 'product', 'total_files',
            'completed_files', 'rejected_files', 'failed_files', 'status', 'created_at'
        ]


class AuditLogSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)

    class Meta:
        model = AuditLog
        fields = ['id', 'username', 'action', 'details', 'ip_address', 'created_at']


class QualityIncidentSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    created_by_username = serializers.CharField(source='created_by.username', read_only=True)
    reviewer_username = serializers.CharField(source='reviewer.username', read_only=True)
    inspection_uuid = serializers.CharField(source='inspection.id', read_only=True)
    inspection_id = serializers.CharField(source='inspection.inspection_id', read_only=True)

    class Meta:
        model = QualityIncident
        fields = [
            'id', 'incident_id', 'inspection_uuid', 'inspection_id', 'product', 'product_name',
            'created_by_username', 'original_prediction', 'inspection_details',
            'summary', 'suggested_actions', 'sop_sources', 'evidence_status',
            'evidence_reason', 'review_status', 'reviewer_username',
            'review_comment', 'reviewed_at', 'created_at', 'updated_at'
        ]


