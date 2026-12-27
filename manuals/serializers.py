from rest_framework import serializers
from manuals.models import Machine, Document, Passage, RevisionLabel, IndexStatus
from manuals.services.pdf_service import validate_pdf_file

class MachineSerializer(serializers.ModelSerializer):
    documents_count = serializers.SerializerMethodField()

    class Meta:
        model = Machine
        fields = ['id', 'machine_id', 'name', 'description', 'created_at', 'documents_count']

    def get_documents_count(self, obj):
        return obj.documents.count()


class DocumentSerializer(serializers.ModelSerializer):
    machine_id = serializers.CharField(source='machine.machine_id', read_only=True)
    machine_name = serializers.CharField(source='machine.name', read_only=True)
    uploaded_by_username = serializers.CharField(source='uploaded_by.username', read_only=True, default='')
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            'id', 'document_id', 'machine', 'machine_id', 'machine_name',
            'title', 'model', 'revision', 'revision_label', 'uploaded_by_username',
            'uploaded_at', 'index_status', 'index_error', 'page_count',
            'passage_count', 'ingestion_warnings', 'file_url'
        ]

    def get_file_url(self, obj):
        return f"/api/documents/{obj.document_id}/file/"


class DocumentUploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = ['machine', 'document_id', 'title', 'model', 'revision', 'file']

    def validate_file(self, value):
        validate_pdf_file(value)
        return value

    def validate_document_id(self, value):
        val = value.strip()
        if Document.objects.filter(document_id__iexact=val).exists():
            raise serializers.ValidationError(f"A manual with Document ID '{val}' already exists.")
        return val


class DocumentRevisionLabelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = ['revision_label']

