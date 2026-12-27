import uuid
from pathlib import Path
from PIL import Image
from django.core.management.base import BaseCommand
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone
from django.contrib.auth.hashers import make_password

from accounts.models import User, Role
from accounts.services.pin_service import hash_pin_for_lookup
from inspections.models import Product, Inspection, InspectionReview, AuditLog
from inspections.services.model_service import get_model_inference
from inspections.services.defect_localizer import localize_defects
from inspections.services.image_validation import validate_image_stream

class Command(BaseCommand):
    help = "Seeds initial InspectAI product, accounts, and sample inspections."

    def handle(self, *args, **options):
        self.stdout.write(self.style.MIGRATE_HEADING("Seeding InspectAI components..."))

        # 1. Product P-PLATE01
        product, _ = Product.objects.get_or_create(
            product_id='P-PLATE01',
            defaults={
                'name': 'Demonstration metal plate',
                'description': 'Target 128x128 grayscale surface matrix metal plate specimen with defect localization.'
            }
        )
        self.stdout.write(self.style.SUCCESS(f"Product verified: {product.product_id}"))

        # 2. Seed Users & Passwords (preserving existing PINs and Face Descriptors)
        seed_users = [
            {'username': 'engineer', 'password': 'Inspect@123', 'role': Role.ENGINEER, 'pin': 'eng001', 'email': 'engineer@manuvault.local'},
            {'username': 'supervisor', 'password': 'Super@123', 'role': Role.SUPERVISOR, 'pin': 'sup001', 'email': 'supervisor@manuvault.local'},
            {'username': 'admin', 'password': 'Admin@123', 'role': Role.ADMIN, 'pin': 'adm001', 'email': 'admin@manuvault.local', 'is_staff': True, 'is_superuser': True},
        ]

        for su in seed_users:
            u, created = User.objects.get_or_create(username=su['username'])
            u.role = su['role']
            u.email = su['email']
            u.set_password(su['password'])
            if 'is_staff' in su:
                u.is_staff = su['is_staff']
                u.is_superuser = su['is_superuser']
            if not u.pin_hash:
                u.pin_prefix = su['pin'][:3]
                u.pin_hash = make_password(su['pin'])
                u.pin_lookup = hash_pin_for_lookup(su['pin'])
                u.pin_created_at = timezone.now()
            u.save()
            self.stdout.write(self.style.SUCCESS(f"User updated: {u.username} (role: {u.role})"))

        # 3. Seed Initial Demonstration Inspections
        eng_user = User.objects.get(username='engineer')
        sup_user = User.objects.get(username='supervisor')

        sample_dir = settings.BASE_DIR / 'Samples/images'
        seed_samples = [
            ('inspection_001.png', 'Defective'),
            ('inspection_002.jpg', 'Normal'),
            ('inspection_003.png', 'Defective'),
            ('inspection_005.png', 'Normal'),
            ('inspection_009.png', 'Defective'),
        ]

        for fname, expected_class in seed_samples:
            img_path = sample_dir / fname
            if not img_path.exists():
                continue

            insp_id = f"INSP-SEED-{fname.replace('.', '-').upper()}"
            if Inspection.objects.filter(inspection_id=insp_id).exists():
                continue

            with open(img_path, 'rb') as f:
                content = f.read()

            pil_img = Image.open(img_path)
            val = validate_image_stream(content, filename=fname)
            pred = get_model_inference(pil_img)
            is_defective = (pred['predicted_class'] == 'Defective')
            loc = localize_defects(pil_img, is_defective=is_defective, defect_prob=pred['defect_probability'])

            insp = Inspection.objects.create(
                inspection_id=insp_id,
                product=product,
                inspector=eng_user,
                original_filename=fname,
                image_hash=val['sha256'],
                width=val['width'],
                height=val['height'],
                status='COMPLETED',
                predicted_class=pred['predicted_class'],
                confidence=pred['confidence'],
                defect_probability=pred['defect_probability'],
                model_version=pred['model_version'],
                decision_threshold=pred['decision_threshold'],
                features=pred['features'],
                localization=loc,
                annotated_image=loc['annotated_image_data_uri']
            )
            insp.image_file.save(fname, ContentFile(content), save=True)

            # Create one confirmed review and one corrected review (pending admin approval)
            if fname == 'inspection_001.png':
                InspectionReview.objects.create(
                    inspection=insp,
                    reviewer=sup_user,
                    decision='CONFIRMED',
                    reviewed_class='Defective',
                    comments='Micro-fracture clearly verified in top-right sector.',
                    admin_approval='APPROVED'
                )
            elif fname == 'inspection_003.png':
                InspectionReview.objects.create(
                    inspection=insp,
                    reviewer=sup_user,
                    decision='CORRECTED',
                    reviewed_class='Normal',
                    comments='Superficial reflection shadow caused false alarm; plate is structurally normal.',
                    admin_approval='PENDING'
                )

        self.stdout.write(self.style.SUCCESS("InspectAI seed complete!"))

