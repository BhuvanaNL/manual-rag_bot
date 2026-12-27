from django.core.management.base import BaseCommand
from manuals.models import Document, IndexStatus
from manuals.services.indexing_service import index_document

class Command(BaseCommand):
    help = "Re-indexes and re-embeds all documents in the database using the currently active EMBEDDING_PROVIDER."

    def handle(self, *args, **options):
        docs = Document.objects.all().order_by('document_id')
        if not docs.exists():
            self.stdout.write(self.style.WARNING("No documents found in database to reindex."))
            return

        self.stdout.write(self.style.MIGRATE_HEADING(f"Re-indexing {docs.count()} documents..."))

        success_count = 0
        fail_count = 0

        for doc in docs:
            self.stdout.write(f"Re-indexing {doc.document_id} ({doc.title})...")
            try:
                index_document(doc, reindex=True)
                self.stdout.write(self.style.SUCCESS(f"  -> SUCCESS ({doc.passage_count} passages)"))
                success_count += 1
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"  -> FAILED: {e}"))
                fail_count += 1

        self.stdout.write(self.style.SUCCESS(f"\nReindexing complete: {success_count} succeeded, {fail_count} failed."))

