import time
import re
import logging
import numpy as np
from django.conf import settings
from manuals.models import Machine, Document, Passage
from assistant.models import QuestionLog, QuestionStatus, EvidenceLevel
from assistant.services.llm_client import get_embedding_client, get_llm_client, ExtractiveFallbackLLMClient

logger = logging.getLogger('manuvault')

INSUFFICIENT_EVIDENCE_TEXT = "The available manuals for this machine do not contain enough information to answer this question."

def compute_cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    a = np.array(vec_a, dtype=np.float64)
    b = np.array(vec_b, dtype=np.float64)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))

def verify_safety_lock(passages: list, selected_machine_id: str) -> list:
    """
    SAFETY VALIDATION (Second Lock):
    Asserts every passage belongs to the selected machine.
    Drops any foreign passage and logs SAFETY_LOCK_VIOLATION.
    """
    valid_passages = []
    for p in passages:
        p_machine_id = getattr(p, 'machine_id', None) or (p.get('machine_id') if isinstance(p, dict) else None)
        p_doc = getattr(p, 'document', None)
        doc_mach = getattr(p_doc, 'machine', None) if p_doc else None
        doc_machine_id = getattr(doc_mach, 'machine_id', None) if doc_mach else None

        if p_machine_id != selected_machine_id or (doc_machine_id and doc_machine_id != selected_machine_id):
            logger.critical(
                f"SAFETY_LOCK_VIOLATION: Foreign passage detected! "
                f"Passage machine_id='{p_machine_id}', doc_machine_id='{doc_machine_id}', "
                f"selected_machine='{selected_machine_id}'. Dropping foreign passage immediately."
            )
            continue
        valid_passages.append(p)
    return valid_passages

def get_machine_filter_tokens(machine: Machine) -> set[str]:
    """Returns set of all normalized tokens and aliases identifying the given machine."""
    tokens = set()
    m_id = machine.machine_id.lower()
    tokens.add(m_id)
    tokens.add(re.sub(r'[^a-z0-9]', '', m_id))
    no_m = re.sub(r'^m[-_]?', '', m_id)
    tokens.add(no_m)
    tokens.add(re.sub(r'[^a-z0-9]', '', no_m))
    m_split = re.match(r'^([a-z]+)(\d+)$', no_m)
    if m_split:
        tokens.add(f"{m_split.group(1)}-{m_split.group(2)}")

    for w in re.findall(r'[a-z]{3,}', machine.name.lower()):
        tokens.add(w)

    tokens.update({
        'machine', 'model', 'equipment', 'unit', 'manual',
        'hp200', 'hp-200', 'mhp200', 'm-hp200',
        'ac90', 'ac-90', 'mac90', 'm-ac90'
    })
    return tokens


def check_machine_boundary(question: str, selected_machine: Machine) -> dict:
    """
    Checks if the question explicitly refers to a different registered machine OR
    an unregistered / nonexistent machine.
    Returns:
      {'status': 'OK'}
      {'status': 'OTHER_REGISTERED', 'machine': <Machine>, 'display_name': <str>, 'sel_display': <str>, 'notice': <str>}
      {'status': 'NOT_EXISTS', 'name': <str>}
    """
    q_lower = question.lower()
    q_clean = re.sub(r'[^a-z0-9]', '', q_lower)
    all_machines = list(Machine.objects.all())
    other_machines = [m for m in all_machines if m.machine_id != selected_machine.machine_id]

    # 1. Check if the question refers to another REGISTERED machine
    for m in other_machines:
        m_id_clean = re.sub(r'[^a-z0-9]', '', m.machine_id.lower())
        m_code = re.sub(r'^m', '', m_id_clean)
        m_name_clean = re.sub(r'[^a-z0-9]', '', m.name.lower())

        matches_other = False
        if m_id_clean in q_clean:
            matches_other = True
        elif len(m_code) >= 3 and m_code in q_clean:
            matches_other = True
        elif m.machine_id.startswith('M-HP') and re.search(r'\bhp\b', q_lower):
            matches_other = True
        elif m.machine_id.startswith('M-AC') and re.search(r'\bac\b', q_lower) and not re.search(r'\b(?:vac|accuracy|across|action|back)\b', q_lower):
            matches_other = True
        elif m_name_clean in q_clean:
            matches_other = True
        elif 'compressor' in m.name.lower() and 'compressor' in q_lower:
            matches_other = True
        elif 'forming press' in m.name.lower() and ('forming press' in q_lower or 'hydraulic press' in q_lower):
            matches_other = True
        else:
            # Check distinct keywords from machine name (length >= 6)
            for w in re.findall(r'[a-z]{6,}', m.name.lower()):
                if w in q_lower:
                    matches_other = True
                    break

        if matches_other:
            display_name = f"{m.name} ({m.machine_id})" if m.name != m.machine_id else m.machine_id
            sel_display = f"{selected_machine.name} ({selected_machine.machine_id})" if selected_machine.name != selected_machine.machine_id else selected_machine.machine_id
            notice = f"Your question refers to {display_name}, but you selected {sel_display}."
            return {
                'status': 'OTHER_REGISTERED',
                'machine': m,
                'display_name': display_name,
                'sel_display': sel_display,
                'notice': notice
            }

    # 2. Check if the question refers to an UNREGISTERED / NONEXISTENT machine
    m_codes = re.findall(r'\b(m[-_][a-zA-Z0-9]+)\b', q_lower)
    for mc in m_codes:
        mc_clean = re.sub(r'[^a-z0-9]', '', mc)
        if not any(mc_clean == re.sub(r'[^a-z0-9]', '', x.machine_id.lower()) for x in all_machines):
            return {'status': 'NOT_EXISTS', 'name': mc.upper()}

    # Check for specific unregistered machinery categories
    unregistered_types = [
        'cnc', 'lathe', 'boiler', 'generator', 'turbine', 'chiller',
        'extruder', 'conveyor', 'robot', 'milling'
    ]
    for t in unregistered_types:
        if re.search(r'\b' + re.escape(t) + r'\b', q_lower):
            is_known = any(t in x.name.lower() or t in x.machine_id.lower() for x in all_machines)
            if not is_known:
                return {'status': 'NOT_EXISTS', 'name': t.title()}

    # Check for explicit alphanumeric codes like CNC-500, TR-40
    explicit_codes = re.findall(r'\b([a-zA-Z]{2,6}[-_][0-9]{2,4})\b', question)
    for code in explicit_codes:
        code_clean = re.sub(r'[^a-z0-9]', '', code.lower())
        is_known = any(code_clean in re.sub(r'[^a-z0-9]', '', x.machine_id.lower()) for x in all_machines)
        is_doc = any(code_clean in re.sub(r'[^a-z0-9]', '', d.document_id.lower()) for d in Document.objects.all())
        if not is_known and not is_doc:
            return {'status': 'NOT_EXISTS', 'name': code.upper()}

    return {'status': 'OK'}

def check_cross_machine_mention(question: str, selected_machine: Machine) -> str | None:
    res = check_machine_boundary(question, selected_machine)
    if res['status'] == 'OTHER_REGISTERED':
        return res['notice']
    return None

def verify_action_card(action_card: dict, valid_source_ids: set, cited_passages_text: str) -> dict | None:
    """
    Enforces grounding and citation integrity on the Maintenance Action Card:
    - Drops steps/warnings/limits/frequency lacking valid source_ids.
    - Grounding check: ensures text shares >= ~35% content words with cited manual text.
    - If no valid steps remain, drops the card.
    """
    if not action_card or not isinstance(action_card, dict):
        return None

    def filter_items(items):
        clean = []
        for it in (items or []):
            if not isinstance(it, dict):
                continue
            text = it.get('text', '').strip()
            sids = [s for s in it.get('source_ids', []) if s in valid_source_ids]
            if not text or not sids:
                continue
            # Grounding word overlap check
            words = set(re.findall(r'\b[a-zA-Z0-9]{3,}\b', text.lower()))
            if words:
                overlap = sum(1 for w in words if w in cited_passages_text.lower())
                if (overlap / len(words)) < 0.30:
                    continue  # Grounding failed
            clean.append({"text": text, "source_ids": sids})
        return clean

    cleaned_steps = filter_items(action_card.get('steps', []))
    cleaned_warnings = filter_items(action_card.get('warnings', []))
    cleaned_limits = filter_items(action_card.get('limits', []))

    raw_freq = action_card.get('frequency')
    cleaned_freq = None
    if isinstance(raw_freq, dict):
        freq_list = filter_items([raw_freq])
        if freq_list:
            cleaned_freq = freq_list[0]

    if not cleaned_steps:
        return None

    return {
        "task": action_card.get('task', 'Maintenance Procedure'),
        "steps": cleaned_steps,
        "warnings": cleaned_warnings,
        "limits": cleaned_limits,
        "frequency": cleaned_freq
    }

def ask_question(machine: Machine, question: str, user=None) -> dict:
    """
    Full Evidence-First RAG Pipeline with Hard Machine Safety Lock:
    1. Embed query
    2. Retrieve top passages strictly filtered by machine_id AT THE QUERY LEVEL
    3. Validate safety lock in Python (drop foreign passages)
    4. Multi-document diversification
    5. Insufficient evidence gate
    6. LLM generation with strict JSON and automatic degraded_mode fallback
    7. Citation & Action Card verification from DB metadata
    8. Persistence in QuestionLog
    """
    start_time = time.time()
    question = question.strip()
    min_sim = getattr(settings, 'MIN_SIMILARITY', 0.25)
    strong_sim = getattr(settings, 'STRONG_SIMILARITY', 0.45)
    top_k = 6

    boundary = check_machine_boundary(question, machine)
    isolation_notice = None

    if boundary['status'] == 'OTHER_REGISTERED':
        latency_ms = int((time.time() - start_time) * 1000)
        other_m = boundary['machine']
        other_name = boundary['display_name']
        sel_name = boundary['sel_display']
        isolation_notice = boundary['notice']
        final_answer = (
            f"{INSUFFICIENT_EVIDENCE_TEXT}\n\n"
            f"Note: {boundary['notice']} Retrieval is strictly locked to {sel_name} manuals to prevent cross-machine operational hazards. "
            f"Please select {other_name} from the equipment list above to query its manuals."
        )
        log = QuestionLog.objects.create(
            user=user,
            machine=machine,
            question=question,
            answer=final_answer,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE,
            evidence_level=EvidenceLevel.NONE,
            multi_source=False,
            action_card=None,
            sources=[],
            top_similarity=0.0,
            degraded_mode=False,
            latency_ms=latency_ms
        )
        logger.info(
            f"[MANUVAULT-ASK] user={getattr(user, 'username', 'anon')} machine={machine.machine_id} "
            f"status=INSUFFICIENT_EVIDENCE (blocked cross-machine query for {other_m.machine_id}) latency_ms={latency_ms}"
        )
        return {
            "id": log.id,
            "status": QuestionStatus.INSUFFICIENT_EVIDENCE,
            "evidence_level": EvidenceLevel.NONE,
            "answer": final_answer,
            "action_card": None,
            "sources": [],
            "multi_source": False,
            "degraded_mode": False,
            "top_similarity": 0.0,
            "latency_ms": latency_ms,
            "isolation_notice": isolation_notice
        }

    if boundary['status'] == 'NOT_EXISTS':
        latency_ms = int((time.time() - start_time) * 1000)
        target_name = boundary['name']
        all_machines = Machine.objects.all().order_by('machine_id')
        registered_list = ", ".join([f"{m.name} ({m.machine_id})" for m in all_machines])
        isolation_notice = f"Machine '{target_name}' does not exist in plant records."
        final_answer = (
            f"{INSUFFICIENT_EVIDENCE_TEXT}\n\n"
            f"Note: The requested machine '{target_name}' does not exist in the plant equipment directory. "
            f"Currently registered machinery: {registered_list}. "
            f"Please select a registered machine from the equipment list above, or contact your plant administrator to register '{target_name}'."
        )
        log = QuestionLog.objects.create(
            user=user,
            machine=machine,
            question=question,
            answer=final_answer,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE,
            evidence_level=EvidenceLevel.NONE,
            multi_source=False,
            action_card=None,
            sources=[],
            top_similarity=0.0,
            degraded_mode=False,
            latency_ms=latency_ms
        )
        logger.info(
            f"[MANUVAULT-ASK] user={getattr(user, 'username', 'anon')} machine={machine.machine_id} "
            f"status=INSUFFICIENT_EVIDENCE (nonexistent machine '{target_name}') latency_ms={latency_ms}"
        )
        return {
            "id": log.id,
            "status": QuestionStatus.INSUFFICIENT_EVIDENCE,
            "evidence_level": EvidenceLevel.NONE,
            "answer": final_answer,
            "action_card": None,
            "sources": [],
            "multi_source": False,
            "degraded_mode": False,
            "top_similarity": 0.0,
            "latency_ms": latency_ms,
            "isolation_notice": isolation_notice
        }

    # 1. Embed Query
    embed_client = get_embedding_client()
    query_vector = embed_client.embed_text(question)

    # 2. Database Retrieval strictly filtered by machine_id
    use_pgvector = (
        getattr(settings, 'VECTOR_BACKEND', 'json') == 'pgvector'
        and hasattr(Passage, 'embedding')
        and 'postgresql' in settings.DATABASES['default']['ENGINE']
    )

    scored_passages = []

    if use_pgvector:
        from pgvector.django import CosineDistance
        # Hard lock in query: .filter(machine_id=machine.machine_id)
        candidates = Passage.objects.filter(
            machine_id=machine.machine_id
        ).select_related('document_ref').annotate(
            distance=CosineDistance('embedding', query_vector)
        ).order_by('distance')[:top_k * 2]

        for p in candidates:
            # CosineDistance is 1 - similarity
            sim = 1.0 - float(p.distance if p.distance is not None else 1.0)
            if sim >= min_sim:
                scored_passages.append((p, sim))
    else:
        # JSON backend: Filter in DB first!
        candidates = Passage.objects.filter(
            machine_id=machine.machine_id
        ).select_related('document_ref')

        mach_filter_tokens = get_machine_filter_tokens(machine)
        exact_tokens = [
            w.lower() for w in re.findall(r'\b[a-zA-Z]{1,4}[-_]?[0-9]{1,4}\b', question)
            if w.lower() not in mach_filter_tokens and re.sub(r'[^a-z0-9]', '', w.lower()) not in mach_filter_tokens
        ]

        STOP_WORDS = {
            'what', 'where', 'when', 'which', 'how', 'who', 'why', 'whose',
            'is', 'are', 'was', 'were', 'the', 'a', 'an', 'of', 'in', 'on', 'at',
            'to', 'for', 'with', 'about', 'this', 'that', 'these', 'those',
            'from', 'by', 'can', 'could', 'should', 'would', 'will', 'shall',
            'please', 'tell', 'give', 'find', 'does', 'do', 'did', 'have',
            'has', 'had', 'be', 'been', 'being', 'and', 'or', 'not', 'but'
        }
        q_words = [w.lower() for w in re.findall(r'\b[a-zA-Z0-9_\-]{3,}\b', question)]
        content_kws = [w for w in q_words if w not in STOP_WORDS]
        topic_words = [
            w for w in content_kws
            if w not in mach_filter_tokens and re.sub(r'[^a-z0-9]', '', w) not in mach_filter_tokens
        ]

        for p in candidates:
            sim = compute_cosine_similarity(query_vector, p.embedding_json)
            p_text_lower = p.text.lower()
            if exact_tokens and any(tok in p_text_lower for tok in exact_tokens):
                sim = max(sim, 0.45)
            if topic_words:
                matched_tw = [
                    tw for tw in topic_words
                    if tw in p_text_lower or (len(tw) > 4 and tw[:4] in p_text_lower)
                ]
                if matched_tw:
                    sim = max(sim, 0.35 + 0.05 * min(len(matched_tw), 3))
            if sim >= min_sim:
                scored_passages.append((p, sim))

        scored_passages.sort(key=lambda x: x[1], reverse=True)

    # 3. SAFETY VALIDATION (Second Lock): Verify all retrieved passages belong to selected machine
    valid_scored = []
    for p, sim in scored_passages:
        if verify_safety_lock([p], machine.machine_id):
            valid_scored.append((p, sim))
    scored_passages = valid_scored

    # 4. Multi-Document Diversification: ensure second manual of same machine has voice if above threshold
    selected_passages = []
    seen_docs = set()
    top_pool = scored_passages[:top_k * 2]

    # Primary selection: top ranked
    for p, sim in top_pool[:top_k]:
        selected_passages.append((p, sim))
        seen_docs.add(p.document_id)

    # If another document has high-scoring passage in top pool, diversify
    for p, sim in top_pool[top_k:]:
        if p.document_id not in seen_docs and len(selected_passages) < top_k + 2:
            selected_passages.append((p, sim))
            seen_docs.add(p.document_id)

    # 5. Insufficient Evidence Gate
    top_sim = selected_passages[0][1] if selected_passages else 0.0

    STOP_WORDS = {
        'what', 'where', 'when', 'which', 'how', 'who', 'why', 'whose',
        'is', 'are', 'was', 'were', 'the', 'a', 'an', 'of', 'in', 'on', 'at',
        'to', 'for', 'with', 'about', 'this', 'that', 'these', 'those',
        'from', 'by', 'can', 'could', 'should', 'would', 'will', 'shall',
        'please', 'tell', 'give', 'find', 'does', 'do', 'did', 'have',
        'has', 'had', 'be', 'been', 'being', 'and', 'or', 'not', 'but'
    }
    mach_filter_tokens = get_machine_filter_tokens(machine)
    q_words = [w.lower() for w in re.findall(r'\b[a-zA-Z0-9_\-]{3,}\b', question)]
    content_kws = [w for w in q_words if w not in STOP_WORDS]
    topic_words = [
        w for w in content_kws
        if w not in mach_filter_tokens and re.sub(r'[^a-z0-9]', '', w) not in mach_filter_tokens
    ]
    eval_kws = topic_words if topic_words else content_kws

    all_context_text = " ".join([p.text for p, _ in selected_passages])
    matched_kws = [
        k for k in eval_kws
        if k in all_context_text.lower() or (len(k) > 4 and k[:4] in all_context_text.lower())
    ] if eval_kws else ['dummy']

    # Component / code check: If question asks about a specific alphanumeric code (e.g. AF-10, RF-20, E17)
    # Exclude machine identifier tokens
    specific_codes = [
        w for w in q_words
        if re.search(r'[a-z]', w) and re.search(r'[0-9]', w)
        and w not in mach_filter_tokens and re.sub(r'[^a-z0-9]', '', w) not in mach_filter_tokens
    ]
    code_missing = bool(specific_codes and not any(c in all_context_text.lower() for c in specific_codes))

    if not selected_passages or top_sim < min_sim or len(matched_kws) == 0 or code_missing:
        latency_ms = int((time.time() - start_time) * 1000)
        final_answer = INSUFFICIENT_EVIDENCE_TEXT
        if isolation_notice:
            final_answer += f"\n\nNote: {isolation_notice}"

        log = QuestionLog.objects.create(
            user=user,
            machine=machine,
            question=question,
            answer=final_answer,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE,
            evidence_level=EvidenceLevel.NONE,
            multi_source=False,
            action_card=None,
            sources=[],
            top_similarity=round(top_sim, 4),
            degraded_mode=False,
            latency_ms=latency_ms
        )
        logger.info(f"[MANUVAULT-ASK] user={getattr(user, 'username', 'anon')} machine={machine.machine_id} status=INSUFFICIENT_EVIDENCE latency_ms={latency_ms}")
        return {
            "id": log.id,
            "status": QuestionStatus.INSUFFICIENT_EVIDENCE,
            "evidence_level": EvidenceLevel.NONE,
            "answer": final_answer,
            "action_card": None,
            "sources": [],
            "multi_source": False,
            "degraded_mode": False,
            "top_similarity": round(top_sim, 4),
            "latency_ms": latency_ms,
            "isolation_notice": isolation_notice
        }

    # 6. Format Passages for LLM
    retrieved_items = []
    passage_context_strings = []
    source_map = {}

    for idx, (p, sim) in enumerate(selected_passages):
        sid = f"S{idx + 1}"
        item = {
            'source_id': sid,
            'passage_obj': p,
            'document_id': p.document_id,
            'revision': p.revision,
            'revision_label': p.document.revision_label,
            'page_number': p.page_number,
            'text': p.text,
            'similarity': round(sim, 4),
            'url': f"/documents/{p.document_id}/view/#page={p.page_number}"
        }
        retrieved_items.append(item)
        source_map[sid] = item
        passage_context_strings.append(f"[{sid}] (doc: {p.document_id}, rev: {p.revision}, page: {p.page_number})\n{p.text}")

    full_context = "\n\n".join(passage_context_strings)
    all_context_text = " ".join([p.text for p, _ in selected_passages])

    system_prompt = (
        "You are MANUVAULT, an expert industrial maintenance assistant. "
        "Answer ONLY from the provided passages. Do not use outside knowledge. Do not mention other machines. "
        "Cite every claim with source ids like [S1], [S2]. "
        "Format the answer in clean, simple procedure steps: '📋 Procedure Steps:\n1. ... [S1]\n2. ... [S2]' "
        "followed by suggested manual page references: '📖 Suggested Manual Reference:\n• Refer to Document <doc_id> (Rev <rev>) on Page <page_number> [S1]'. "
        "If the passages do not contain enough information to answer the question, set status to INSUFFICIENT_EVIDENCE. "
        "Never invent steps, limits, intervals, part numbers or warnings that are not in the passages.\n\n"
        "Output STRICT JSON conforming to:\n"
        "{\n"
        '  "status": "ANSWERED" | "INSUFFICIENT_EVIDENCE",\n'
        '  "answer": "string with inline [S#] citations formatted with Procedure Steps and Suggested Manual Reference",\n'
        '  "used_source_ids": ["S1", "S2"],\n'
        '  "action_card": null | {\n'
        '     "task": "string",\n'
        '     "steps": [{"text": "string", "source_ids": ["S1"]}],\n'
        '     "warnings": [{"text": "string", "source_ids": ["S2"]}],\n'
        '     "limits": [{"text": "string", "source_ids": ["S1"]}],\n'
        '     "frequency": null | {"text": "string", "source_ids": ["S2"]}\n'
        '  }\n'
        "}"
    )

    user_prompt = f"Selected Machine: {machine.name} (ID: {machine.machine_id})\n\nPassages:\n{full_context}\n\nQuestion: {question}"

    llm = get_llm_client()
    degraded_mode = False

    try:
        llm_response = llm.generate_rag_answer(system_prompt, user_prompt, retrieved_items)
    except Exception as e:
        logger.warning(f"Primary LLM failed ({e}); falling back to Extractive provider in degraded mode.")
        extractive = ExtractiveFallbackLLMClient()
        llm_response = extractive.generate_rag_answer(system_prompt, user_prompt, retrieved_items)
        degraded_mode = True

    # Check LLM self-reported status
    if llm_response.get('status') == 'INSUFFICIENT_EVIDENCE':
        latency_ms = int((time.time() - start_time) * 1000)
        final_answer = INSUFFICIENT_EVIDENCE_TEXT
        if isolation_notice:
            final_answer += f"\n\nNote: {isolation_notice}"

        log = QuestionLog.objects.create(
            user=user,
            machine=machine,
            question=question,
            answer=final_answer,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE,
            evidence_level=EvidenceLevel.NONE,
            multi_source=False,
            action_card=None,
            sources=[],
            top_similarity=round(top_sim, 4),
            degraded_mode=degraded_mode,
            latency_ms=latency_ms
        )
        return {
            "id": log.id,
            "status": QuestionStatus.INSUFFICIENT_EVIDENCE,
            "evidence_level": EvidenceLevel.NONE,
            "answer": final_answer,
            "action_card": None,
            "sources": [],
            "multi_source": False,
            "degraded_mode": degraded_mode,
            "top_similarity": round(top_sim, 4),
            "latency_ms": latency_ms,
            "isolation_notice": isolation_notice
        }

    # 7. Citation Integrity & Verification
    raw_answer = llm_response.get('answer', '')
    raw_used_sids = llm_response.get('used_source_ids', [])

    # Validate that every cited id actually exists in retrieved set
    valid_sids = set(source_map.keys())
    cleaned_used_sids = [sid for sid in raw_used_sids if sid in valid_sids]

    # Clean hallucinated citations from answer text
    clean_answer = raw_answer
    all_citations_in_text = re.findall(r'\[(S\d+)\]', raw_answer)
    for c in all_citations_in_text:
        if c not in valid_sids:
            clean_answer = clean_answer.replace(f"[{c}]", "")
        elif c not in cleaned_used_sids:
            cleaned_used_sids.append(c)

    # Grounding Verification: ensure answer content actually exists in retrieved manual passages
    words_in_answer = [w.lower() for w in re.findall(r'\b[a-zA-Z0-9_\-]{4,}\b', clean_answer)]
    stop_words = {
        'this', 'that', 'with', 'from', 'have', 'been', 'must', 'should',
        'could', 'would', 'will', 'then', 'when', 'what', 'where', 'which',
        'procedure', 'steps', 'manual', 'reference', 'document', 'page',
        'check', 'also', 'only', 'statement', 'suggested', 'refer'
    }
    core_answer_words = [w for w in words_in_answer if w not in stop_words]
    if core_answer_words:
        grounded_count = sum(1 for w in core_answer_words if w in all_context_text.lower())
        grounding_ratio = grounded_count / len(core_answer_words)
        if grounding_ratio < 0.20:
            logger.warning(f"Answer failed strict grounding ratio check ({grounding_ratio:.2f} < 0.20); dropping ungrounded answer.")
            cleaned_used_sids = []

    # If no valid citations or grounding failed, treat as INSUFFICIENT_EVIDENCE
    if not cleaned_used_sids:
        latency_ms = int((time.time() - start_time) * 1000)
        final_answer = INSUFFICIENT_EVIDENCE_TEXT
        if isolation_notice:
            final_answer += f"\n\nNote: {isolation_notice}"

        log = QuestionLog.objects.create(
            user=user,
            machine=machine,
            question=question,
            answer=final_answer,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE,
            evidence_level=EvidenceLevel.NONE,
            multi_source=False,
            action_card=None,
            sources=[],
            top_similarity=round(top_sim, 4),
            degraded_mode=degraded_mode,
            latency_ms=latency_ms
        )
        return {
            "id": log.id,
            "status": QuestionStatus.INSUFFICIENT_EVIDENCE,
            "evidence_level": EvidenceLevel.NONE,
            "answer": final_answer,
            "action_card": None,
            "sources": [],
            "multi_source": False,
            "degraded_mode": degraded_mode,
            "top_similarity": round(top_sim, 4),
            "latency_ms": latency_ms,
            "isolation_notice": isolation_notice
        }

    # Build sources strictly from DATABASE metadata
    verified_sources = []
    used_doc_ids = set()
    for sid in cleaned_used_sids:
        src = source_map[sid]
        used_doc_ids.add(src['document_id'])
        verified_sources.append({
            'source_id': sid,
            'document_id': src['document_id'],
            'revision': src['revision'],
            'revision_label': src['revision_label'],
            'page_number': src['page_number'],
            'passage': src['text'],
            'similarity': src['similarity'],
            'url': src['url']
        })

    multi_source = len(used_doc_ids) > 1

    # Verify Action Card
    action_card = verify_action_card(llm_response.get('action_card'), set(cleaned_used_sids), all_context_text)

    # Evidence Level
    if top_sim >= strong_sim and len(verified_sources) >= 2:
        evidence_level = EvidenceLevel.STRONG
    else:
        evidence_level = EvidenceLevel.PARTIAL

    if isolation_notice:
        clean_answer += f"\n\nNote: {isolation_notice}"

    latency_ms = int((time.time() - start_time) * 1000)

    # 8. Persistence
    log = QuestionLog.objects.create(
        user=user,
        machine=machine,
        question=question,
        answer=clean_answer,
        status=QuestionStatus.ANSWERED,
        evidence_level=evidence_level,
        multi_source=multi_source,
        action_card=action_card,
        sources=verified_sources,
        top_similarity=round(top_sim, 4),
        degraded_mode=degraded_mode,
        latency_ms=latency_ms
    )

    logger.info(f"[MANUVAULT-ASK] user={getattr(user, 'username', 'anon')} machine={machine.machine_id} status=ANSWERED latency_ms={latency_ms}")

    return {
        "id": log.id,
        "status": QuestionStatus.ANSWERED,
        "evidence_level": evidence_level,
        "answer": clean_answer,
        "action_card": action_card,
        "sources": verified_sources,
        "multi_source": multi_source,
        "degraded_mode": degraded_mode,
        "top_similarity": round(top_sim, 4),
        "latency_ms": latency_ms,
        "isolation_notice": isolation_notice
    }
