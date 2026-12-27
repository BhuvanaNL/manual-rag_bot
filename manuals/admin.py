from django.contrib import admin
from manuals.models import Machine, Document, Passage

@admin.register(Machine)
class MachineAdmin(admin.ModelAdmin):
    list_display = ('machine_id', 'name', 'created_at')
    search_fields = ('machine_id', 'name')

@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('document_id', 'machine', 'title', 'revision', 'revision_label', 'index_status', 'page_count', 'passage_count')
    list_filter = ('machine', 'index_status', 'revision_label')
    search_fields = ('document_id', 'title', 'model')

@admin.register(Passage)
class PassageAdmin(admin.ModelAdmin):
    list_display = ('document_id', 'machine_id', 'revision', 'page_number', 'chunk_index')
    list_filter = ('machine_id', 'document_id', 'revision')
    search_fields = ('text', 'document_id')

