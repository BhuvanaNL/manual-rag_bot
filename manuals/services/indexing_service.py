import logging
from django.db import transaction
from django.conf import settings
from manuals.models import Document, Passage, IndexStatus
from manuals.services.pdf_service import extract_pdf_content
from assistant.services.llm_client import get_embedding_client, DimensionMismatchError

logger = logging.getLogger('manuvault')

def index_document(document: Document, reindex: bool = False):
    """
    Synchronously extracts, chunks, embeds, and indexes a manual PDF.
    Wraps DB operations in transaction.atomic.
    Handles INDEXING -> INDEXED / FAILED state transitions cleanly.
    """
    logger.info(f"Starting indexing for document: {document.document_id} ({document.title})")
    document.index_status = IndexStatus.INDEXING
    document.index_error = ""
    document.save(update_fields=['index_status', 'index_error'])

    try:
        # Extract text per page
        chunks, total_pages, warnings = extract_pdf_content(document.file)
        document.page_count = total_pages
        document.ingestion_warnings = warnings

        if not chunks:
            raise ValueError("No extractable text found in this PDF document.")

        # Batch embed passages
        client = get_embedding_client()
        expected_dim = getattr(settings, 'EMBEDDING_DIM', 384)

        texts = [c['text'] for c in chunks]
        embeddings = []
        batch_size = 32
        for i in range(0, len(texts), batch_size):
            batch_texts = texts[i:i + batch_size]
            batch_vectors = client.embed_batch(batch_texts)
            embeddings.extend(batch_vectors)

        # Build Passage objects
        passages_to_create = []
        has_pgvector = hasattr(Passage, 'embedding')

        for idx, (chunk_data, vec) in enumerate(zip(chunks, embeddings)):
            if len(vec) != expected_dim:
                raise DimensionMismatchError(
                    f"Generated vector length {len(vec)} does not match configured EMBEDDING_DIM={expected_dim}."
                )

            p = Passage(
                document_ref=document,
                machine_ref=document.machine,
                machine_id=document.machine.machine_id,
                document_id=document.document_id,
                revision=document.revision,
                page_number=chunk_data['page_number'],
                chunk_index=chunk_data['chunk_index'],
                text=chunk_data['text'],
                embedding_json=vec,
            )
            if has_pgvector:
                p.embedding = vec
            passages_to_create.append(p)

        with transaction.atomic():
            if reindex:
                document.passages.all().delete()

            Passage.objects.bulk_create(passages_to_create, batch_size=100)

            document.passage_count = len(passages_to_create)
            document.index_status = IndexStatus.INDEXED
            document.index_error = ""
            document.save(update_fields=['page_count', 'passage_count', 'ingestion_warnings', 'index_status', 'index_error'])

        logger.info(f"Successfully indexed document {document.document_id}: {total_pages} pages, {len(passages_to_create)} passages.")
        return True

    except Exception as e:
        logger.exception(f"Indexing failed for {document.document_id}: {e}")
        document.index_status = IndexStatus.FAILED
        document.index_error = str(e)
        document.save(update_fields=['index_status', 'index_error'])
        raise
