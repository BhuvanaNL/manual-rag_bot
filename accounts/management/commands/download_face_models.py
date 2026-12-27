import os
import urllib.request
from pathlib import Path
from django.core.management.base import BaseCommand
from django.conf import settings

BASE_WEIGHTS_URL = "https://raw.githubusercontent.com/justadudewhohacks/face-api.js/master/weights/"

REQUIRED_MODEL_FILES = [
    "tiny_face_detector_model-weights_manifest.json",
    "tiny_face_detector_model-shard1",
    "face_landmark_68_model-weights_manifest.json",
    "face_landmark_68_model-shard1",
    "face_recognition_model-weights_manifest.json",
    "face_recognition_model-shard1",
    "face_recognition_model-shard2",
]

class Command(BaseCommand):
    help = "Downloads face-api.js model weights into static/models/ for client-side face recognition and liveness detection."

    def add_arguments(self, parser):
        parser.add_argument('--force', action='store_true', help='Re-download models even if they already exist.')

    def handle(self, *args, **options):
        models_dir = settings.BASE_DIR / 'static' / 'models'
        models_dir.mkdir(parents=True, exist_ok=True)
        force = options.get('force', False)

        self.stdout.write(self.style.MIGRATE_HEADING(f"Target directory: {models_dir}"))

        downloaded = 0
        skipped = 0

        for filename in REQUIRED_MODEL_FILES:
            target_path = models_dir / filename
            if target_path.exists() and not force:
                self.stdout.write(f"  [EXISTS] {filename} ({target_path.stat().st_size} bytes)")
                skipped += 1
                continue

            url = BASE_WEIGHTS_URL + filename
            self.stdout.write(f"  [DOWNLOADING] {filename} from {url}...")
            try:
                urllib.request.urlretrieve(url, target_path)
                self.stdout.write(self.style.SUCCESS(f"  [DOWNLOADED] {filename} ({target_path.stat().st_size} bytes)"))
                downloaded += 1
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"  [FAILED] Could not download {filename}: {e}"))

        self.stdout.write(self.style.SUCCESS(f"\nDone! Downloaded: {downloaded}, Skipped: {skipped}, Total models: {len(REQUIRED_MODEL_FILES)}"))

