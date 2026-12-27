from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
from datetime import timedelta

class Role(models.TextChoices):
    ADMIN = 'ADMIN', 'Admin'
    ENGINEER = 'ENGINEER', 'Engineer'
    SUPERVISOR = 'SUPERVISOR', 'Supervisor'

class User(AbstractUser):
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.ENGINEER,
        help_text="Role determining application permissions"
    )
    # Face authentication data
    face_descriptor = models.JSONField(
        null=True,
        blank=True,
        help_text="128-dimensional float vector representing the enrolled face"
    )
    face_snapshot = models.BinaryField(
        null=True,
        blank=True,
        help_text="Compressed JPEG snapshot captured at enrollment"
    )
    face_enrolled_at = models.DateTimeField(null=True, blank=True)

    # Backup PIN authentication data
    pin_hash = models.CharField(
        max_length=255,
        blank=True,
        help_text="Hashed PIN stored using Django make_password"
    )
    pin_lookup = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        help_text="SHA-256 hash of plain PIN for enforcing global uniqueness"
    )
    pin_prefix = models.CharField(max_length=3, blank=True)
    pin_created_at = models.DateTimeField(null=True, blank=True)

    # Lockout tracking
    failed_pin_attempts = models.IntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    def is_locked_out(self):
        if self.locked_until and timezone.now() < self.locked_until:
            return True
        return False

    def record_pin_failure(self):
        self.failed_pin_attempts += 1
        if self.failed_pin_attempts >= 5:
            self.locked_until = timezone.now() + timedelta(minutes=15)
        self.save(update_fields=['failed_pin_attempts', 'locked_until'])

    def reset_pin_lockout(self):
        if self.failed_pin_attempts > 0 or self.locked_until is not None:
            self.failed_pin_attempts = 0
            self.locked_until = None
            self.save(update_fields=['failed_pin_attempts', 'locked_until'])

    def __str__(self):
        return f"{self.username} ({self.role})"


class LoginAudit(models.Model):
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='login_audits')
    attempted_username = models.CharField(max_length=150)
    method = models.CharField(max_length=10, choices=[('FACE', 'FACE'), ('PIN', 'PIN')])
    success = models.BooleanField()
    distance = models.FloatField(null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']
        verbose_name = 'Login Audit'
        verbose_name_plural = 'Login Audits'

    def __str__(self):
        res = "SUCCESS" if self.success else "FAILED"
        return f"[{self.timestamp:%Y-%m-%d %H:%M:%S}] {self.attempted_username} ({self.method}) -> {res}"

