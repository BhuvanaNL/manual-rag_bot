import os
import sys
import django

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "manuvault.settings")
django.setup()

from inspections.services import sop_rag_service

mappings = sop_rag_service.load_product_sop_mappings()
print("Mappings keys:", list(mappings.keys()))

status, reason, pages, docs = sop_rag_service.get_product_sop_evidence("P-PLATE01")
print("P-PLATE01 Evidence status:", status)
print("Pages extracted:", len(pages))
for p in pages:
    print(f"  Doc: {p['document_id']} | Page: {p['pdf_page']} | len: {len(p['text'])}")

g_status, g_reason, g_pages, g_docs = sop_rag_service.get_product_sop_evidence("P-GASKET02")
print("P-GASKET02 Evidence status:", g_status)
print(f"P-GASKET02 pages: {len(g_pages)}")

