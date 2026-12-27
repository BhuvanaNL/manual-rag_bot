from django.core.management.base import BaseCommand
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from accounts.models import User, Role
from accounts.services.pin_service import hash_pin_for_lookup

class Command(BaseCommand):
    help = "Creates deterministic demo users for hackathon rehearsal (admin, engineer, supervisor) with known PINs."

    def handle(self, *args, **options):
        demo_accounts = [
            {
                'username': 'admin',
                'password': 'admin123',
                'email': 'admin@manuvault.local',
                'role': Role.ADMIN,
                'first_name': 'System',
                'last_name': 'Administrator',
                'pin': 'adm001',
                'prefix': 'adm',
                'is_staff': True,
                'is_superuser': True,
            },
            {
                'username': 'engineer',
                'password': 'engineer123',
                'email': 'engineer@manuvault.local',
                'role': Role.ENGINEER,
                'first_name': 'Field',
                'last_name': 'Engineer',
                'pin': 'eng001',
                'prefix': 'eng',
                'is_staff': False,
                'is_superuser': False,
            },
            {
                'username': 'supervisor',
                'password': 'supervisor123',
                'email': 'supervisor@manuvault.local',
                'role': Role.SUPERVISOR,
                'first_name': 'Plant',
                'last_name': 'Supervisor',
                'pin': 'sup001',
                'prefix': 'sup',
                'is_staff': False,
                'is_superuser': False,
            },
        ]

        self.stdout.write(self.style.MIGRATE_HEADING("Creating demo users for MANUVAULT rehearsal..."))

        for acc in demo_accounts:
            user, created = User.objects.get_or_create(username=acc['username'])
            user.role = acc['role']
            user.email = acc['email']
            user.first_name = acc['first_name']
            user.last_name = acc['last_name']
            user.is_staff = acc['is_staff']
            user.is_superuser = acc['is_superuser']
            user.set_password(acc['password'])

            # Set backup PIN
            pin = acc['pin']
            user.pin_prefix = acc['prefix']
            user.pin_hash = make_password(pin)
            user.pin_lookup = hash_pin_for_lookup(pin)
            user.pin_created_at = timezone.now()
            user.failed_pin_attempts = 0
            user.locked_until = None
            user.save()

            action = "Created" if created else "Updated"
            self.stdout.write(
                self.style.SUCCESS(
                    f"[{action}] Role: {user.role:10} | Username: {user.username:12} | Password: {acc['password']:12} | Backup PIN: {pin}"
                )
            )

        self.stdout.write(self.style.SUCCESS("\nDemo accounts ready! You can login immediately via PIN or register face profiles."))

