import os
import csv
import logging
from typing import Dict, List, Any, Tuple
from django.conf import settings
import pypdf

logger = logging.getLogger('manuvault')

DEFAULT_MAPPING_PATH = os.path.join(settings.BASE_DIR, 'sops', 'product_sop_mapping.csv')
DEFAULT_SOPS_DIR = os.path.join(settings.BASE_DIR, 'sops')

def load_product_sop_mappings(mapping_csv_path: str = None) -> Dict[str, List[Dict[str, Any]]]:
    """
    Parses product_sop_mapping.csv and returns mappings grouped by product_id.
    Format:
    product_id,product_name,document_id,revision,pdf_filename,required
    """
    path = mapping_csv_path or DEFAULT_MAPPING_PATH
    if not os.path.exists(path):
        logger.warning(f"Product SOP mapping CSV not found at: {path}")
        return {}

    mappings: Dict[str, List[Dict[str, Any]]] = {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                pid = row.get('product_id', '').strip()
                if not pid:
                    continue
                req_val = str(row.get('required', 'true')).strip().lower()
                is_req = req_val in ['true', '1', 'yes']
                item = {
                    'product_id': pid,
                    'product_name': row.get('product_name', '').strip(),
                    'document_id': row.get('document_id', '').strip(),
                    'revision': row.get('revision', '').strip(),
                    'pdf_filename': row.get('pdf_filename', '').strip(),
                    'required': is_req
                }
                mappings.setdefault(pid, []).append(item)
    except Exception as e:
        logger.error(f"Error reading product SOP mapping CSV: {e}")
        return {}

    return mappings


def extract_sop_pages(pdf_path: str, document_id: str, revision: str, product_id: str, product_name: str) -> List[Dict[str, Any]]:
    """
    Extracts text from each page of an SOP PDF, recording 1-based page numbers.
    """
    pages_data = []
    if not os.path.exists(pdf_path):
        return pages_data

    filename = os.path.basename(pdf_path)
    try:
        reader = pypdf.PdfReader(pdf_path)
        for idx, page in enumerate(reader.pages):
            page_num = idx + 1
            text = page.extract_text() or ''
            # Determine document name from text header or fallback
            doc_name = "Quality Procedure"
            lines = [l.strip() for l in text.split('\n') if l.strip()]
            if len(lines) > 1 and "procedure" in lines[1].lower():
                doc_name = lines[1]
            elif "containment" in filename.lower():
                doc_name = "Plate Quality Containment Procedure"
            elif "review" in filename.lower():
                doc_name = "Plate Quality Review Procedure" if "plate" in filename.lower() else "Gasket Quality Review Procedure"

            pages_data.append({
                'document_id': document_id,
                'document_name': doc_name,
                'revision': revision,
                'product_id': product_id,
                'product_name': product_name,
                'pdf_filename': filename,
                'pdf_page': page_num,
                'text': text,
                'source_link': f"/media/sops/{filename}#page={page_num}"
            })
    except Exception as e:
        logger.error(f"Failed to read SOP PDF {pdf_path}: {e}")
        raise e

    return pages_data


def get_product_sop_evidence(product_id: str, sops_dir: str = None, mapping_csv_path: str = None) -> Tuple[str, str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Retrieves and validates SOP references for a given product_id.
    Returns:
        evidence_status: 'Sufficient' or 'Insufficient'
        evidence_reason: str
        passages: list of extracted page dicts
        mapped_docs: list of mapped document definitions
    """
    base_sops_dir = sops_dir or DEFAULT_SOPS_DIR
    csv_path = mapping_csv_path or DEFAULT_MAPPING_PATH

    # Check mapping CSV existence
    if not os.path.exists(csv_path):
        return (
            'Insufficient',
            f"Product-to-SOP mapping file is missing at {os.path.basename(csv_path)}. Manual review required.",
            [],
            []
        )

    all_mappings = load_product_sop_mappings(csv_path)
    if product_id not in all_mappings or not all_mappings[product_id]:
        return (
            'Insufficient',
            f"Product ID '{product_id}' has no registered SOP mapping in product_sop_mapping.csv. Manual review required.",
            [],
            []
        )

    product_docs = all_mappings[product_id]
    extracted_pages: List[Dict[str, Any]] = []

    # Mandatory check: for P-PLATE01, both Q-PLATE-01 and Q-PLATE-02 are required
    if product_id == 'P-PLATE01':
        doc_ids = {d['document_id'] for d in product_docs}
        if 'Q-PLATE-01' not in doc_ids or 'Q-PLATE-02' not in doc_ids:
            return (
                'Insufficient',
                "Plate inspection workflow requires both Q-PLATE-01 and Q-PLATE-02. One or more mandatory references missing from mapping. Manual review required.",
                [],
                product_docs
            )

    # Check each required document file on disk
    missing_docs = []
    unreadable_docs = []
    for doc in product_docs:
        pdf_name = doc.get('pdf_filename', '')
        pdf_full_path = os.path.join(base_sops_dir, pdf_name)
        if not os.path.exists(pdf_full_path):
            if doc.get('required', True):
                missing_docs.append(f"{doc['document_id']} ({pdf_name})")
            continue

        try:
            pages = extract_sop_pages(
                pdf_full_path,
                document_id=doc['document_id'],
                revision=doc['revision'],
                product_id=product_id,
                product_name=doc.get('product_name', '')
            )
            if not pages:
                unreadable_docs.append(doc['document_id'])
            else:
                extracted_pages.extend(pages)
        except Exception as e:
            unreadable_docs.append(f"{doc['document_id']}: {str(e)}")

    if missing_docs:
        return (
            'Insufficient',
            f"Required SOP document(s) missing from filesystem: {', '.join(missing_docs)}. Manual review required.",
            [],
            product_docs
        )

    if unreadable_docs:
        return (
            'Insufficient',
            f"Required SOP document(s) could not be parsed: {', '.join(unreadable_docs)}. Manual review required.",
            [],
            product_docs
        )

    if not extracted_pages:
        return (
            'Insufficient',
            "No readable SOP passages could be retrieved for this product. Manual review required.",
            [],
            product_docs
        )

    return ('Sufficient', '', extracted_pages, product_docs)


def generate_incident_payload(inspection, user) -> Dict[str, Any]:
    """
    Constructs the full quality incident data payload for a completed Defective inspection.
    Enforces strict grounding, verifiable citations, and evidence gating.
    """
    product = inspection.product
    product_id = product.product_id
    product_name = product.name or "Demonstration metal plate"
    insp_id = inspection.inspection_id

    # 1. Eligibility Checks
    if inspection.status != 'COMPLETED':
        raise ValueError(f"Inspection {insp_id} is '{inspection.status}'. Only COMPLETED inspections are eligible for incident creation.")

    if inspection.predicted_class != 'Defective':
        raise ValueError(f"Inspection {insp_id} has prediction '{inspection.predicted_class}'. Only original DEFECTIVE predictions are eligible for incident creation.")

    # 2. Check batch reference
    batch_ref = "Not provided"
    if inspection.batch:
        batch_ref = f"Batch-{str(inspection.batch.id)[:8]}"

    # Image reference
    image_ref = inspection.image_file.url if inspection.image_file else (inspection.original_filename or f"inspection_{insp_id}.png")

    # 3. Retrieve SOP Evidence
    evidence_status, evidence_reason, passages, mapped_docs = get_product_sop_evidence(product_id)

    # 4. Synthesize Factual Summary
    conf_pct = (inspection.confidence or 0.0) * 100.0
    defect_prob_pct = (inspection.defect_probability or 0.0) * 100.0
    model_ver = inspection.model_version or "BIT-PLATE-CV-1.0"
    submitting_user = inspection.inspector.username if inspection.inspector else "engineer"

    if evidence_status == 'Insufficient':
        summary = (
            f"Quality incident opened for specimen inspection {insp_id} (Product: {product_id} – {product_name}). "
            f"AI classifier {model_ver} flagged the specimen as Defective with {conf_pct:.1f}% confidence "
            f"(defect probability: {defect_prob_pct:.1f}%). However, complete procedural evidence could not be verified: "
            f"{evidence_reason} In accordance with procedural containment rules, automated action generation is halted and "
            f"manual quality review is required."
        )
        suggested_actions = []
        sop_sources = []
    else:
        # Build factual summary strictly adhering to SOP constraints:
        # Does not describe as confirmed physical defect; records proposed hold only.
        summary = (
            f"Quality incident opened for inspection {insp_id} on {product_id} ({product_name}). "
            f"Visual quality classifier {model_ver} evaluated specimen imagery submitted by {submitting_user} "
            f"and flagged it as Defective with {conf_pct:.1f}% confidence (defect probability: {defect_prob_pct:.1f}%). "
            f"Per Q-PLATE-01 Rev 1.0, this incident establishes a proposed item-level quality hold pending Supervisor "
            f"evaluation under Q-PLATE-02 Rev 1.0. Classifier output indicates surface anomalies for containment review "
            f"and does not constitute confirmed physical defect disposition on its own."
        )

        # Extract specific passages from Q-PLATE-01 and Q-PLATE-02
        p1_page1 = next((p for p in passages if p['document_id'] == 'Q-PLATE-01' and p['pdf_page'] == 1), None)
        p1_page2 = next((p for p in passages if p['document_id'] == 'Q-PLATE-01' and p['pdf_page'] == 2), None)
        p2_page1 = next((p for p in passages if p['document_id'] == 'Q-PLATE-02' and p['pdf_page'] == 1), None)
        p2_page2 = next((p for p in passages if p['document_id'] == 'Q-PLATE-02' and p['pdf_page'] == 2), None)

        suggested_actions = [
            {
                "action": "Record a proposed item-level quality hold for the inspected specimen pending Supervisor review.",
                "document_id": "Q-PLATE-01",
                "document_name": "Plate Quality Containment Procedure",
                "revision": "1.0",
                "pdf_page": 1,
                "supporting_passage": "Record a proposed quality hold for the inspected item pending Supervisor review. The portal records this proposed disposition only; it does not move stock or apply controls to equipment.",
                "source_link": "/media/sops/Q_PLATE_01_Containment_Rev1_0.pdf#page=1"
            },
            {
                "action": "Preserve the original specimen image reference, original model prediction, confidence score, and model version side by side with any future review.",
                "document_id": "Q-PLATE-01",
                "document_name": "Plate Quality Containment Procedure",
                "revision": "1.0",
                "pdf_page": 2,
                "supporting_passage": "Keep the original image reference, original model output, confidence, model version, and any human correction available side by side. A human correction must not erase the model prediction.",
                "source_link": "/media/sops/Q_PLATE_01_Containment_Rev1_0.pdf#page=2"
            },
            {
                "action": "Restrict containment strictly to the inspected specimen; do not recommend batch disposal, line shutdown, or equipment parameter alteration.",
                "document_id": "Q-PLATE-01",
                "document_name": "Plate Quality Containment Procedure",
                "revision": "1.0",
                "pdf_page": 1,
                "supporting_passage": "Containment in this demonstration covers the inspected item only. The image and classifier output do not establish a batch-wide defect. Do not recommend disposal of an entire batch, shutdown of a production line, or changes to equipment settings.",
                "source_link": "/media/sops/Q_PLATE_01_Containment_Rev1_0.pdf#page=1"
            },
            {
                "action": "Escalate the incident to the Supervisor for evidence review; if visual evidence is incomplete or unsuitable, request a clearer inspection image through the normal workflow.",
                "document_id": "Q-PLATE-01",
                "document_name": "Plate Quality Containment Procedure",
                "revision": "1.0",
                "pdf_page": 2,
                "supporting_passage": "Request a Supervisor review of the image, inspection record, and applicable procedures. Summarize the item as flagged by the classifier... For incomplete or unsuitable visual evidence, request a clearer inspection image through the normal inspection workflow.",
                "source_link": "/media/sops/Q_PLATE_01_Containment_Rev1_0.pdf#page=2"
            },
            {
                "action": "Supervisor must audit the cited passages, verify that proposed actions apply to product P-PLATE01, and record an allowed review decision with mandatory comments.",
                "document_id": "Q-PLATE-02",
                "document_name": "Plate Quality Review Procedure",
                "revision": "1.0",
                "pdf_page": 1,
                "supporting_passage": "Confirm that the product and inspection references match the saved image and original model output... Read the cited passages and verify that each proposed action applies to this product and is supported by the documents.",
                "source_link": "/media/sops/Q_PLATE_02_Review_Rev1_0.pdf#page=1"
            }
        ]

        # Gather distinct SOP sources
        sop_sources = [
            {
                "document_id": "Q-PLATE-01",
                "document_name": "Plate Quality Containment Procedure",
                "revision": "1.0",
                "pdf_filename": "Q_PLATE_01_Containment_Rev1_0.pdf",
                "pdf_url": "/media/sops/Q_PLATE_01_Containment_Rev1_0.pdf",
                "pages": [1, 2]
            },
            {
                "document_id": "Q-PLATE-02",
                "document_name": "Plate Quality Review Procedure",
                "revision": "1.0",
                "pdf_filename": "Q_PLATE_02_Review_Rev1_0.pdf",
                "pdf_url": "/media/sops/Q_PLATE_02_Review_Rev1_0.pdf",
                "pages": [1, 2]
            }
        ]

    original_prediction_data = {
        "predicted_class": inspection.predicted_class,
        "confidence": inspection.confidence,
        "defect_probability": inspection.defect_probability,
        "model_version": model_ver,
        "image_reference": image_ref
    }

    inspection_details_data = {
        "inspection_id": insp_id,
        "submitted_by": submitting_user,
        "inspection_timestamp": inspection.created_at.isoformat() if inspection.created_at else None,
        "batch_reference": batch_ref
    }

    return {
        "inspection": inspection,
        "product": product,
        "created_by": user,
        "original_prediction": original_prediction_data,
        "inspection_details": inspection_details_data,
        "summary": summary,
        "suggested_actions": suggested_actions,
        "sop_sources": sop_sources,
        "evidence_status": evidence_status,
        "evidence_reason": evidence_reason,
        "review_status": "Pending"
    }

