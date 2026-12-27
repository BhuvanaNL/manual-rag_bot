import os
import sys
from pathlib import Path
from django.core.management.base import BaseCommand
from django.conf import settings
from django.db import connection

from assistant.services.llm_client import get_embedding_client, get_llm_client, ExtractiveFallbackLLMClient

class Command(BaseCommand):
    help = "Runs pre-flight system diagnostics across DB, pgvector, embeddings, LLM, face models, and storage."

    def handle(self, *args, **options):
        self.stdout.write(self.style.MIGRATE_HEADING("=" * 70))
        self.stdout.write(self.style.MIGRATE_HEADING("   MANUVAULT PRE-FLIGHT SYSTEM VERIFICATION"))
        self.stdout.write(self.style.MIGRATE_HEADING("=" * 70))

        checks = []

        # 1. Database Connection
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            checks.append(("Database Connection", "PASS", f"Engine: {settings.DB_ENGINE}"))
        except Exception as e:
            checks.append(("Database Connection", "FAIL", str(e)))

        # 2. Vector Backend / Extension
        if getattr(settings, 'VECTOR_BACKEND', 'json') == 'pgvector':
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'")
                    row = cursor.fetchone()
                if row:
                    checks.append(("pgvector Extension", "PASS", "Extension 'vector' installed in PostgreSQL"))
                else:
                    checks.append(("pgvector Extension", "FAIL", "pgvector extension is missing!"))
            except Exception as e:
                checks.append(("pgvector Extension", "FAIL", str(e)))
        else:
            checks.append(("Vector Backend", "PASS", "Using JSONField + NumPy cosine backend"))

        # 3. Embedding Provider & Dimension
        try:
            client = get_embedding_client()
            test_vec = client.embed_text("MANUVAULT preflight test")
            expected_dim = getattr(settings, 'EMBEDDING_DIM', 384)
            if len(test_vec) == expected_dim:
                checks.append(("Embedding Provider", "PASS", f"{settings.EMBEDDING_PROVIDER} (dim: {len(test_vec)})"))
            else:
                checks.append(("Embedding Provider", "FAIL", f"Returned dim {len(test_vec)} != expected {expected_dim}"))
        except Exception as e:
            checks.append(("Embedding Provider", "FAIL", str(e)))

        # 4. LLM Provider
        try:
            llm = get_llm_client()
            if isinstance(llm, ExtractiveFallbackLLMClient):
                checks.append(("LLM Provider", "PASS", "Extractive Fallback (zero-API offline mode active)"))
            else:
                checks.append(("LLM Provider", "PASS", f"OpenAI-compatible ({settings.LLM_MODEL})"))
        except Exception as e:
            checks.append(("LLM Provider", "WARN", f"LLM error ({e}), will fall back to Extractive provider"))

        # 5. Face Model Files
        models_dir = settings.BASE_DIR / 'static' / 'models'
        required_models = [
            "tiny_face_detector_model-weights_manifest.json",
            "tiny_face_detector_model-shard1",
            "face_landmark_68_model-weights_manifest.json",
            "face_landmark_68_model-shard1",
            "face_recognition_model-weights_manifest.json",
            "face_recognition_model-shard1",
            "face_recognition_model-shard2",
        ]
        missing_models = [f for f in required_models if not (models_dir / f).exists()]
        if not missing_models:
            checks.append(("Face Models", "PASS", f"All {len(required_models)} model weight files present"))
        else:
            checks.append(("Face Models", "WARN", f"{len(missing_models)} files missing. Run 'python manage.py download_face_models'"))

        # 6. Media Directory Writable
        media_root = Path(settings.MEDIA_ROOT)
        try:
            media_root.mkdir(parents=True, exist_ok=True)
            test_file = media_root / '.preflight_test'
            test_file.write_text("test")
            test_file.unlink()
            checks.append(("Media Storage", "PASS", f"Writable: {media_root}"))
        except Exception as e:
            checks.append(("Media Storage", "FAIL", str(e)))

        # Output Results Table
        self.stdout.write("\n" + "-" * 70)
        all_passed = True
        for name, status_str, detail in checks:
            if status_str == "PASS":
                status_styled = self.style.SUCCESS(f"[{status_str}]")
            elif status_str == "WARN":
                status_styled = self.style.WARNING(f"[{status_str}]")
            else:
                status_styled = self.style.ERROR(f"[{status_str}]")
                all_passed = False

            self.stdout.write(f"{status_styled:<10} {name:<22} : {detail}")

        self.stdout.write("-" * 70)
        if all_passed:
            self.stdout.write(self.style.SUCCESS("All mandatory pre-flight checks PASSED! System ready for demo.\n"))
        else:
            self.stdout.write(self.style.ERROR("Some checks failed. Review the table above before demo.\n"))

