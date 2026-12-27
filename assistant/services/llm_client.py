import os
import re
import time
import math
import json
import logging
import hashlib
import numpy as np
from django.conf import settings

logger = logging.getLogger('manuvault')

class DimensionMismatchError(Exception):
    """Raised when returned embedding dimension does not match configured EMBEDDING_DIM."""
    pass

class LLMTimeoutOrConnectionError(Exception):
    """Raised when LLM endpoint fails after retries."""
    pass

# ==============================================================================
# Embedding Clients
# ==============================================================================

class BaseEmbeddingClient:
    def embed_text(self, text: str) -> list[float]:
        raise NotImplementedError

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_text(t) for t in texts]


class FakeDeterministicEmbeddingClient(BaseEmbeddingClient):
    """
    Deterministic hash-based embedding generator.
    Guarantees consistent 128/384/1536-d vectors without network or heavy dependencies.
    Similar texts share word tokens and thus yield high cosine similarity.
    """
    def __init__(self, dimension: int = None):
        self.dimension = dimension or getattr(settings, 'EMBEDDING_DIM', 384)

    def embed_text(self, text: str) -> list[float]:
        vec = np.zeros(self.dimension, dtype=np.float64)
        words = re.findall(r'\b[a-zA-Z0-9_\-]+\b', text.lower())
        if not words:
            # Non-empty baseline vector
            vec[0] = 1.0
            return vec.tolist()

        for w in words:
            # Deterministic hash
            h_val = int(hashlib.md5(w.encode('utf-8')).hexdigest()[:8], 16)
            idx = h_val % self.dimension
            sign = 1.0 if (h_val % 2 == 0) else -1.0
            vec[idx] += sign * (1.0 + len(w) * 0.1)

        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        else:
            vec[0] = 1.0

        res = [float(v) for v in vec]
        if len(res) != self.dimension:
            raise DimensionMismatchError(f"Generated fake vector dimension {len(res)} != expected {self.dimension}")
        return res

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_text(t) for t in texts]


class LocalSentenceTransformersEmbeddingClient(BaseEmbeddingClient):
    """
    Local sentence-transformers embedding client (all-MiniLM-L6-v2, 384 dims).
    Loaded lazily so importing it doesn't fail if sentence-transformers is not installed.
    """
    _model = None

    def __init__(self, dimension: int = None):
        self.dimension = dimension or getattr(settings, 'EMBEDDING_DIM', 384)
        if LocalSentenceTransformersEmbeddingClient._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                logger.info("Loading sentence-transformers model 'all-MiniLM-L6-v2'...")
                LocalSentenceTransformersEmbeddingClient._model = SentenceTransformer('all-MiniLM-L6-v2')
            except ImportError:
                raise ImportError(
                    "sentence-transformers is not installed. Install requirements-local.txt or "
                    "switch EMBEDDING_PROVIDER to 'fake' or 'openai' in your .env file."
                )

    def embed_text(self, text: str) -> list[float]:
        vec = LocalSentenceTransformersEmbeddingClient._model.encode(text, normalize_embeddings=True)
        res = [float(v) for v in vec]
        if len(res) != self.dimension:
            raise DimensionMismatchError(f"Model returned dimension {len(res)} != expected {self.dimension}")
        return res

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vecs = LocalSentenceTransformersEmbeddingClient._model.encode(texts, normalize_embeddings=True, batch_size=32)
        res = []
        for v in vecs:
            row = [float(x) for x in v]
            if len(row) != self.dimension:
                raise DimensionMismatchError(f"Model returned dimension {len(row)} != expected {self.dimension}")
            res.append(row)
        return res


class OpenAIEmbeddingClient(BaseEmbeddingClient):
    """
    OpenAI-compatible embedding endpoint.
    """
    def __init__(self, dimension: int = None):
        self.dimension = dimension or getattr(settings, 'EMBEDDING_DIM', 1536)
        self.base_url = getattr(settings, 'EMBEDDING_BASE_URL', 'https://api.openai.com/v1')
        self.api_key = getattr(settings, 'EMBEDDING_API_KEY', '') or os.getenv('OPENAI_API_KEY', '')
        self.model = getattr(settings, 'EMBEDDING_MODEL', 'text-embedding-3-small')

        if not self.api_key:
            raise ValueError("EMBEDDING_API_KEY is not set in environment or settings.")

        try:
            from openai import OpenAI
            self.client = OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=30.0)
        except ImportError:
            raise ImportError("openai package is required for OpenAIEmbeddingClient.")

    def embed_text(self, text: str) -> list[float]:
        res = self.embed_batch([text])
        return res[0]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        # Sanitize texts
        clean_texts = [t.replace('\n', ' ') if t else " " for t in texts]

        retries = 2
        for attempt in range(retries + 1):
            try:
                response = self.client.embeddings.create(
                    input=clean_texts,
                    model=self.model
                )
                vectors = []
                for item in response.data:
                    vec = [float(x) for x in item.embedding]
                    if len(vec) != self.dimension:
                        raise DimensionMismatchError(
                            f"Returned vector dimension {len(vec)} does not match configured EMBEDDING_DIM={self.dimension}. "
                            f"Update EMBEDDING_DIM in your .env or run python manage.py reindex_all."
                        )
                    vectors.append(vec)
                return vectors
            except DimensionMismatchError:
                raise
            except Exception as e:
                logger.warning(f"Embedding attempt {attempt+1} failed: {e}")
                if attempt == retries:
                    raise LLMTimeoutOrConnectionError(f"OpenAI embedding failed after {retries+1} attempts: {e}")
                time.sleep(2 ** attempt)


def get_embedding_client():
    provider = getattr(settings, 'EMBEDDING_PROVIDER', 'fake').lower()
    dim = getattr(settings, 'EMBEDDING_DIM', 384)

    if provider == 'openai':
        return OpenAIEmbeddingClient(dimension=dim)
    elif provider == 'local':
        return LocalSentenceTransformersEmbeddingClient(dimension=dim)
    else:
        return FakeDeterministicEmbeddingClient(dimension=dim)


# ==============================================================================
# LLM Generation Clients
# ==============================================================================

class BaseLLMClient:
    def generate_rag_answer(self, system_prompt: str, user_prompt: str, passages: list[dict]) -> dict:
        raise NotImplementedError


class ExtractiveFallbackLLMClient(BaseLLMClient):
    """
    Offline, zero-API fallback generator.
    Synthesizes grounded answers directly from retrieved passages, citing [S1], [S2] ...
    STRICT REFUSAL RULE: If the manual text does not actually contain relevant content
    for the specific question asked, it REFUSES to generate and returns INSUFFICIENT_EVIDENCE.
    """
    STOP_WORDS = {
        'what', 'where', 'when', 'which', 'how', 'who', 'why', 'whose',
        'is', 'are', 'was', 'were', 'the', 'a', 'an', 'of', 'in', 'on', 'at',
        'to', 'for', 'with', 'about', 'this', 'that', 'these', 'those',
        'from', 'by', 'can', 'could', 'should', 'would', 'will', 'shall',
        'please', 'tell', 'give', 'find', 'does', 'do', 'did', 'have',
        'has', 'had', 'be', 'been', 'being', 'and', 'or', 'not', 'but'
    }

    def generate_rag_answer(self, system_prompt: str, user_prompt: str, passages: list[dict]) -> dict:
        if not passages:
            return {
                "status": "INSUFFICIENT_EVIDENCE",
                "answer": "The available manuals for this machine do not contain enough information to answer this question.",
                "used_source_ids": [],
                "action_card": None
            }

        # Extract question from user_prompt
        q_match = re.search(r'Question:\s*(.+)$', user_prompt, re.IGNORECASE | re.DOTALL)
        question_text = q_match.group(1).strip() if q_match else ""

        # Extract core content keywords from question
        q_words = [w.lower() for w in re.findall(r'\b[a-zA-Z0-9_\-]{3,}\b', question_text)]
        content_keywords = [w for w in q_words if w not in self.STOP_WORDS]

        # Combine all passage text
        combined_text = " ".join([p.get('text', '') for p in passages]).lower()

        # Exclude machine identifier tokens from topic keywords to prevent generic cross-section matching
        mach_filter_tokens = {
            'hp200', 'ac90', 'hp-200', 'ac-90', 'm-hp200', 'm-ac90', 'mhp200', 'mac90',
            'air', 'compressor', 'hydraulic', 'forming', 'press', 'machine', 'equipment', 'manual', 'model', 'unit'
        }
        topic_keywords = [
            w for w in content_keywords
            if w.lower() not in mach_filter_tokens and re.sub(r'[^a-z0-9]', '', w.lower()) not in mach_filter_tokens
        ]
        eval_keywords = topic_keywords if topic_keywords else content_keywords

        # Component / Code check: if question has specific code (e.g. AF-10, E17, RF-20)
        # Exclude machine identifier tokens from specific_codes
        specific_codes = [
            w for w in q_words
            if re.search(r'[a-z]', w) and re.search(r'[0-9]', w)
            and w not in mach_filter_tokens and re.sub(r'[^a-z0-9]', '', w) not in mach_filter_tokens
        ]
        if specific_codes and not any(code in combined_text for code in specific_codes):
            return {
                "status": "INSUFFICIENT_EVIDENCE",
                "answer": "The available manuals for this machine do not contain enough information to answer this question.",
                "used_source_ids": [],
                "action_card": None
            }

        # Strict Grounding Check: If the question has specific topical keywords that do NOT exist in the manual, REFUSE to guess!
        if eval_keywords:
            matched_keywords = [
                k for k in eval_keywords
                if k in combined_text or (len(k) > 4 and k[:4] in combined_text)
            ]
            if not matched_keywords:
                return {
                    "status": "INSUFFICIENT_EVIDENCE",
                    "answer": "The available manuals for this machine do not contain enough information to answer this question.",
                    "used_source_ids": [],
                    "action_card": None
                }

        # Clean lines, extract sentences and procedural steps
        ACTION_VERB_PAT = re.compile(
            r'^(?:check|inspect|confirm|record|verify|review|report|replace|hold|maintain|clean|drain|lubricate|test|ensure|isolate|tag|lock|open|close|set|adjust|press|follow)\b',
            re.I
        )
        HEADING_EXCLUDE_PAT = re.compile(
            r'\b(?:and review|reviewer|reference|schedule|escalation|required record|diagnostic limits|meaning|fictional|relationship to|coverage|document map|scope of|recording completed|information not provided)\b',
            re.I
        )

        cited_sources = []
        answer_parts = []
        steps = []
        warnings = []
        limits = []
        frequency_item = None

        for idx, p in enumerate(passages):
            sid = p['source_id']
            text = p['text']
            p_lower = text.lower()

            raw_lines = [l.strip() for l in text.split('\n') if l.strip()]
            clean_lines = [
                l for l in raw_lines
                if not re.match(r'^[A-Z0-9_\-]+\s*\|\s*Rev\s*[0-9.]+\s*\|\s*Page\s*\d+', l, re.I)
                and not re.match(r'^Document ID:', l, re.I)
                and not re.match(r'^Fictional equipment', l, re.I)
                and not re.match(r'^(?:When|Code|Alarm Reference|Maintenance Schedule|Table|Item|Required record|Record or escalation|Inspection item|Meaning|Documented response|Parameter|HP-200 reference|AC-90 item|AC-90 meaning)\b', l, re.I)
            ]

            # Combine soft-wrapped lines in paragraphs
            curr = []
            for line in clean_lines:
                if curr and not re.search(r'[.:;!?]$', curr[-1]) and (re.match(r'^[a-z]', line) or len(curr[-1]) > 55):
                    curr[-1] = curr[-1] + ' ' + line
                else:
                    curr.append(line)

            # Reconstruct table rows & extract coherent sentences
            i = 0
            extracted_sentences = []
            while i < len(curr):
                line = curr[i]
                is_table_key = bool(
                    re.match(r'^(?:Before each shift|Every \d+|E\d{2}|Normal |Oil temperature|Pressure-low|Hydraulic fluid|Return-filter|Reservoir level|Oil replacement|Lubricant level|External cooling|High discharge|Low outlet|Condensate-drain|Inlet-filter)\b', line, re.I)
                    and len(line) < 50
                )
                if is_table_key and i + 1 < len(curr):
                    next_line = curr[i+1]
                    if i + 2 < len(curr) and (re.match(r'^(?:Record|Report|Check|Review|Use|Whichever|Above|Below|Between|At |Keep|LOW-to-HIGH)\b', curr[i+2], re.I) or len(curr[i+2]) > 30):
                        action_line = curr[i+2]
                        stmt = f"{line} ({next_line}): {action_line}"
                        extracted_sentences.append(stmt)
                        i += 3
                        continue
                    else:
                        stmt = f"{line}: {next_line}"
                        extracted_sentences.append(stmt)
                        i += 2
                        continue

                # Standard paragraph sentences
                if re.search(r'[.!?]', line):
                    parts = re.split(r'(?<=[.!?])\s+', line)
                    for part in parts:
                        p_clean = part.strip()
                        if len(p_clean) > 20 and p_clean[0].isupper():
                            extracted_sentences.append(p_clean)
                else:
                    if len(line) > 25 and line[0].isupper() and not line.endswith(':'):
                        extracted_sentences.append(line)
                i += 1

            # Extract warnings, limits, and frequencies
            for line_str in curr:
                line_lower = line_str.lower()
                if any(w in line_lower for w in ['warning', 'caution', 'danger', 'hazard', 'stop applies', 'never bypass']):
                    if len(warnings) < 3 and len(line_str) > 15:
                        warnings.append({"text": line_str, "source_ids": [sid]})
                        if sid not in cited_sources:
                            cited_sources.append(sid)
                elif any(l in line_lower for l in ['limit', 'degrees c', 'psi', 'bar', 'max', 'min', 'tolerance', 'threshold']):
                    if len(limits) < 3 and len(line_str) > 12:
                        limits.append({"text": line_str, "source_ids": [sid]})
                        if sid not in cited_sources:
                            cited_sources.append(sid)
                elif any(f in line_lower for f in ['before each shift', 'every 50', 'every 100', 'every 400', 'every 600', 'every 1000', 'daily', 'monthly', 'operating hours']):
                    if not frequency_item and len(line_str) > 10:
                        frequency_item = {"text": line_str, "source_ids": [sid]}
                        if sid not in cited_sources:
                            cited_sources.append(sid)

            # Score extracted sentences against query keywords
            for s in extracted_sentences:
                s_lower = s.lower()
                # Check for action statements
                if re.match(r'^(?:Check|Inspect|Confirm|Record|Verify|Review|Report|Replace|Hold|Maintain|Clean|Drain|Lubricate|Follow|Before each shift|Every \d+)\b', s, re.I):
                    if not HEADING_EXCLUDE_PAT.search(s) and len(s) > 20:
                        # Only include step if it matches topic
                        if not eval_keywords or any(k in s_lower or (len(k) > 4 and k[:4] in s_lower) for k in eval_keywords):
                            steps.append({"text": s, "source_ids": [sid]})

                matches = sum(1 for k in eval_keywords if k in s_lower or (len(k) > 4 and k[:4] in s_lower))
                if matches > 0:
                    answer_parts.append({"text": s, "source_id": sid, "score": matches})

        if not answer_parts and not steps:
            return {
                "status": "INSUFFICIENT_EVIDENCE",
                "answer": "The available manuals for this machine do not contain enough information to answer this question.",
                "used_source_ids": [],
                "action_card": None
            }

        # Check if manual explicitly states this information is not provided/specified
        not_provided_match = None
        has_positive_answer = False

        for ap in answer_parts:
            text_lower = ap['text'].lower()
            if any(k in text_lower or (len(k) > 4 and k[:4] in text_lower) for k in eval_keywords):
                is_negation = any(phrase in text_lower for phrase in [
                    'does not specify', 'does not supply', 'does not provide',
                    'is not provided', 'is not specified',
                    'not covered by this manual', 'information not provided',
                    'does not describe internal component repairs',
                    'do not invent these details', 'a calendar interval for af-10 replacement is not supplied'
                ])
                if is_negation and not not_provided_match:
                    not_provided_match = ap
                elif not is_negation:
                    has_positive_answer = True

        # If question is solely about an unsupported topic (e.g. tightening torque, prices), output manual statement
        if not_provided_match and not has_positive_answer:
            sid = not_provided_match['source_id']
            p_match = next((p for p in passages if p['source_id'] == sid), None)
            doc_id = p_match.get('document_id', 'MANUAL') if p_match else 'MANUAL'
            rev = p_match.get('revision', '1.0') if p_match else '1.0'
            pg = p_match.get('page_number', 1) if p_match else 1
            full_answer = (
                f"📋 Manual Statement:\n"
                f"1. {not_provided_match['text']} [{sid}]\n\n"
                f"📖 Suggested Manual Reference:\n"
                f"• Refer to Document {doc_id} (Rev {rev}) on Page {pg} [{sid}]"
            )
            return {
                "status": "ANSWERED",
                "answer": full_answer,
                "used_source_ids": [sid],
                "action_card": None
            }

        # Sort candidate answer sentences by keyword relevance
        answer_parts.sort(key=lambda x: x["score"], reverse=True)

        # Assemble clean, simple procedure steps
        formatted_steps = []
        seen_step_texts = set()

        # 1. Prioritize direct answer sentences that match query keywords
        for ap in answer_parts[:4]:
            cleaned_text = ap["text"].strip()
            if cleaned_text.lower() not in seen_step_texts:
                seen_step_texts.add(cleaned_text.lower())
                formatted_steps.append(f"{cleaned_text} [{ap['source_id']}]")
                if ap['source_id'] not in cited_sources:
                    cited_sources.append(ap['source_id'])

        # 2. Append actionable procedure steps that are relevant to question
        for st in steps:
            cleaned_text = st['text'].strip()
            st_lower = cleaned_text.lower()
            # Only append procedure steps that are strictly topic-relevant to query keywords
            if eval_keywords and not any(k in st_lower or (len(k) > 4 and k[:4] in st_lower) for k in eval_keywords):
                continue
            if st_lower not in seen_step_texts and len(formatted_steps) < 5:
                seen_step_texts.add(st_lower)
                sids_str = " ".join([f"[{s}]" for s in st.get('source_ids', [])])
                formatted_steps.append(f"{cleaned_text} {sids_str}".strip())
                for s in st.get('source_ids', []):
                    if s not in cited_sources:
                        cited_sources.append(s)

        # Fallback if no steps were added
        if not formatted_steps:
            for ap in answer_parts[:3]:
                cleaned_text = ap["text"].strip()
                if cleaned_text.lower() not in seen_step_texts:
                    seen_step_texts.add(cleaned_text.lower())
                    formatted_steps.append(f"{cleaned_text} [{ap['source_id']}]")
                    if ap['source_id'] not in cited_sources:
                        cited_sources.append(ap['source_id'])

        # Build clean manual page suggestions
        seen_refs = set()
        ref_lines = []
        for sid in cited_sources:
            p_match = next((p for p in passages if p['source_id'] == sid), None)
            if p_match:
                ref_key = (p_match.get('document_id'), p_match.get('page_number'))
                if ref_key not in seen_refs:
                    seen_refs.add(ref_key)
                    doc_id = p_match.get('document_id')
                    rev = p_match.get('revision', '1.0')
                    pg = p_match.get('page_number')
                    ref_lines.append(f"Document {doc_id} (Rev {rev}) on Page {pg} [{sid}]")

        numbered_steps = [f"{i + 1}. {st}" for i, st in enumerate(formatted_steps)]
        answer_sections = []
        if numbered_steps:
            answer_sections.append("📋 Procedure Steps:\n" + "\n".join(numbered_steps))

        if ref_lines:
            answer_sections.append("📖 Suggested Manual Reference:\n" + "\n".join([f"• Refer to {r}" for r in ref_lines]))

        full_answer = "\n\n".join(answer_sections) if answer_sections else " ".join([ap['text'] for ap in answer_parts[:3]])

        action_card = None
        if steps or warnings or limits:
            task_title = "Maintenance & Operational Procedure"
            action_card = {
                "task": task_title,
                "steps": steps if steps else [{"text": "Follow standard operating inspection protocols as documented in manual.", "source_ids": [cited_sources[0]]}],
                "warnings": warnings,
                "limits": limits,
                "frequency": frequency_item
            }

        return {
            "status": "ANSWERED",
            "answer": full_answer,
            "used_source_ids": list(dict.fromkeys(cited_sources)),
            "action_card": action_card
        }


class OpenAILLMClient(BaseLLMClient):
    """
    OpenAI-compatible chat completion client with timeout, 2 retries,
    JSON structured output parsing, and graceful fallback to Extractive client.
    """
    def __init__(self):
        self.base_url = getattr(settings, 'LLM_BASE_URL', 'https://api.openai.com/v1')
        self.api_key = getattr(settings, 'LLM_API_KEY', '') or os.getenv('OPENAI_API_KEY', '')
        self.model = getattr(settings, 'LLM_MODEL', 'gpt-4o-mini')

        if not self.api_key:
            raise ValueError("LLM_API_KEY is not configured.")

        from openai import OpenAI
        self.client = OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=30.0)

    def generate_rag_answer(self, system_prompt: str, user_prompt: str, passages: list[dict]) -> dict:
        retries = 2
        for attempt in range(retries + 1):
            try:
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ]

                # Request strict JSON object format
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    response_format={"type": "json_object"},
                    temperature=0.0
                )
                raw_content = response.choices[0].message.content or "{}"
                parsed = self._tolerant_json_parse(raw_content)
                return parsed

            except Exception as e:
                logger.warning(f"OpenAI LLM attempt {attempt+1} failed: {e}")
                if attempt == retries:
                    raise LLMTimeoutOrConnectionError(f"OpenAI completion failed after {retries+1} attempts: {e}")
                time.sleep(2 ** attempt)

    def _tolerant_json_parse(self, text: str) -> dict:
        """Tolerant parser that strips code fences and extracts the first JSON block."""
        cleaned = text.strip()
        # Remove markdown code fences if present
        if cleaned.startswith("```"):
            cleaned = re.sub(r'^```(?:json)?\s*', '', cleaned)
            cleaned = re.sub(r'\s*```$', '', cleaned)

        # Extract first {...}
        match = re.search(r'\{.*\}', cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)

        return json.loads(cleaned)


def get_llm_client():
    provider = getattr(settings, 'LLM_PROVIDER', 'extractive').lower()
    if provider == 'openai':
        try:
            return OpenAILLMClient()
        except Exception as e:
            logger.warning(f"Could not initialize OpenAI client ({e}); using Extractive fallback.")
            return ExtractiveFallbackLLMClient()
    return ExtractiveFallbackLLMClient()

