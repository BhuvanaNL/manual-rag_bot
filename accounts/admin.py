from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from accounts.models import User, LoginAudit

@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'role', 'pin_prefix', 'failed_pin_attempts', 'locked_until', 'is_staff')
    list_filter = ('role', 'is_staff', 'is_superuser', 'is_active')
    fieldsets = UserAdmin.fieldsets + (
        ('MANUVAULT Identity & Security', {
            'fields': ('role', 'pin_prefix', 'pin_hash', 'pin_lookup', 'pin_created_at', 'failed_pin_attempts', 'locked_until', 'face_enrolled_at')
        }),
    )

@admin.register(LoginAudit)
class LoginAuditAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'attempted_username', 'method', 'success', 'distance', 'ip')
    list_filter = ('method', 'success', 'timestamp')
    search_fields = ('attempted_username', 'ip')
    readonly_fields = [f.name for f in LoginAudit._meta.fields]

