from django.contrib import admin
from inspections.models import Product, Inspection, InspectionBatch, InspectionReview, AuditLog

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('product_id', 'name', 'is_active', 'created_at')
    search_fields = ('product_id', 'name')

@admin.register(Inspection)
class InspectionAdmin(admin.ModelAdmin):
    list_display = ('inspection_id', 'product', 'inspector', 'predicted_class', 'confidence', 'status', 'created_at')
    list_filter = ('predicted_class', 'status', 'product')
    search_fields = ('inspection_id', 'original_filename', 'inspector__username')

@admin.register(InspectionBatch)
class InspectionBatchAdmin(admin.ModelAdmin):
    list_display = ('id', 'submitted_by', 'product', 'total_files', 'completed_files', 'status', 'created_at')
    list_filter = ('status', 'product')

@admin.register(InspectionReview)
class InspectionReviewAdmin(admin.ModelAdmin):
    list_display = ('inspection', 'reviewer', 'decision', 'reviewed_class', 'admin_approval', 'created_at')
    list_filter = ('decision', 'reviewed_class', 'admin_approval')

@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'action', 'ip_address')
    list_filter = ('action',)

