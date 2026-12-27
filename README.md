# MANUVAULT – Manufacturing Manual Assistant
> **Evidence-First Industrial RAG Assistant with Hard Machine Isolation Locks, Maintenance Action Cards, Biometric Face Scan, and Supervisor Knowledge Gap Radar.**

---

## 1. Product Positioning & Value Proposition

**MANUVAULT** is engineered specifically for manufacturing and industrial plant environments where incorrect answers cause equipment damage, safety violations, or line shutdowns.

| Ordinary PDF Chatbot | MANUVAULT Industrial Assistant |
|---|---|
| **Permissive Search:** Searches all documents across all machinery simultaneously, risking cross-machine procedural confusion. | **Hard Machine Safety Lock:** Equipment selection is locked at the database query level AND re-verified in Python before generation. Foreign manual passages are dropped immediately. |
| **Hallucinates Guesses:** Guesses intervals, part numbers, and torque specs when text is missing. | **Evidence-First Gate:** Strict insufficient evidence threshold. Refuses to guess, reporting: *"The available manuals for this machine do not contain enough information to answer this question."* |
| **Unstructured Prose:** Dumps raw chat paragraphs that technicians struggle to read on the plant floor. | **Actionable Maintenance Cards:** Extracts structured tasks, numbered sequential steps, highlighted warning/caution boxes, operating limits, and inspection frequencies. |
| **Unaware of Gaps:** Black box that conceals documentation failures from leadership. | **Supervisor Knowledge Gap Radar:** Aggregates repeated unanswered technician inquiries to reveal exactly where equipment manuals fail. |
| **Revision-Blind:** Mixes old and new manuals without distinction. | **Revision-Aware:** Every passage, citation chip, and answer card explicitly displays its document ID, revision, and administrative lifecycle status. |
| **Inconvenient Auth:** Vulnerable text passwords typed with greasy gloves. | **Biometric Face Scan + Backup PIN:** Fast client-side face recognition with eye-blink liveness detection, backed by unique 6-character backup PINs (`adm###`, `eng###`, `sup###`). |

---

## 2. System Architecture & Tech Stack

- **Backend:** Python 3.11+ / 3.14, Django 5.x / 6.x, Django REST Framework.
- **Database & Vectors:**
  - **Docker Mode:** PostgreSQL 16 with `pgvector` (`image: pgvector/pgvector:pg16`), HNSW cosine indexes, and `VectorExtension()`.
  - **Standalone Demo Mode:** SQLite with `VECTOR_BACKEND=json` and NumPy vector cosine similarity. Runs without Docker or external DB setup!
- **PDF Extraction:** PyMuPDF (`fitz`) extracting 1-based physical PDF pages, paragraph-aware text chunking with 150-char overlap, and empty-page warning tracking.
- **Embeddings & LLM (Configurable via `.env`):**
  - **Embeddings:** `fake` (deterministic word-hash vectors for instant offline testing/demo), `local` (`sentence-transformers all-MiniLM-L6-v2`), or `openai` (`text-embedding-3-small`).
  - **LLM:** `extractive` (offline synthesizer generating cited answers and action cards directly from manual text) or `openai` (`gpt-4o-mini`).
  - **Resilience:** Automatic degraded-mode fallback to extractive synthesis on LLM timeout or network disruption; never returns 500!
- **Frontend:** Server-rendered Django templates, Bootstrap 5, Bootstrap Icons, responsive CSS, and vanilla JavaScript.
- **Biometric Security:** Client-side `face-api.js` (served via CDN + local neural weights in `static/models/`) with Eye Aspect Ratio (EAR) blink detection and Euclidean duplicate-enrollment prevention.

---

## 3. Project Directory Tree

```
manual_rag_bot/
├── manage.py
├── requirements.txt
├── requirements-local.txt
├── docker-compose.yml
├── .env.example
├── .env
├── machine_manual_index.csv
├── seed_manuals/                       # Official equipment PDFs
│   ├── AC90_Operations_Maintenance_Rev1_0.pdf
│   ├── HP200_Maintenance_Rev1_0.pdf
│   └── HP200_Operations_Rev1_0.pdf
├── scripts/
│   ├── download_face_models.sh
│   └── download_face_models.bat
├── manuvault/                          # Project configuration
│   ├── __init__.py
│   ├── settings.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
├── accounts/                           # Identity, Biometrics & PINs
│   ├── models.py                       # User, Role, LoginAudit
│   ├── permissions.py                  # IsAdmin, IsEngineer, IsSupervisor
│   ├── serializers.py
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   ├── services/
│   │   ├── face_service.py             # 128-d descriptor math & duplicate guard
│   │   └── pin_service.py              # Unique PIN generator & lockout
│   └── management/commands/
│       ├── create_demo_users.py        # Rehearsal accounts (adm001, eng001, sup001)
│       └── download_face_models.py     # Downloads weights into static/models/
├── manuals/                            # PDF Extraction, Indexing & Documents
│   ├── models.py                       # Machine, Document, Passage (with vector/json)
│   ├── serializers.py
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   ├── services/
│   │   ├── pdf_service.py              # PyMuPDF 1-based page chunker
│   │   └── indexing_service.py         # Batch embed & atomic database storage
│   └── management/commands/
│       ├── seed_manuals.py             # Registers machines & indexes official PDFs
│       └── reindex_all.py              # Re-embeds all passages when model changes
├── assistant/                          # RAG Engine, Action Cards & Radar
│   ├── models.py                       # QuestionLog with citations & evidence level
│   ├── serializers.py
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   ├── exceptions.py                   # Standardized JSON 500 error handler
│   ├── tests.py                        # Complete 19-test automated test suite
│   ├── services/
│   │   ├── llm_client.py               # Embedding & LLM providers + fallback
│   │   ├── rag_service.py              # Query-lock, safety check, action cards
│   │   └── radar_service.py            # Knowledge Gap Radar analytics
│   └── management/commands/
│       └── preflight.py                # Pre-flight diagnostic verification
├── static/
│   ├── css/style.css                   # Industrial theme styling
│   ├── js/
│   │   ├── face_auth.js                # Biometric scan & EAR blink detection
│   │   ├── assistant.js                # Machine lock, queries, PDF page modal
│   │   ├── supervisor.js               # Radar KPIs & log drawer
│   │   └── admin.js                    # Manual upload & PIN regeneration
│   └── models/                         # 7 face-api.js neural model files
└── templates/
    ├── base.html                       # Dark slate navbar & industrial footer
    ├── accounts/
    │   ├── login.html                  # Face scan + PIN login tabs
    │   └── signup.html                 # Biometric enrollment & one-time PIN
    ├── assistant/
    │   ├── assistant.html              # Engineer workbench & action cards
    │   ├── supervisor.html             # Knowledge Gap Radar
    │   └── admin_panel.html            # Machines, Manuals, Users & Audit
    └── manuals/
        └── pdf_viewer.html             # Embedded PDF viewer with #page=
```

---

## 4. Quickstart Setup Guide

### 4.1 Prerequisites
- Python 3.11, 3.12, 3.13, or 3.14.
- Optional: Docker Desktop (only required if running with PostgreSQL + pgvector).

### 4.2 Step-by-Step Installation

```bash
# 1. Navigate to the project directory
cd manual_rag_bot

# 2. Create and activate a virtual environment (optional but recommended)
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

# 3. Install core dependencies
pip install -r requirements.txt

# (Optional: install sentence-transformers for local neural embeddings)
# pip install -r requirements-local.txt
```

### 4.3 Configure Environment (`.env`)
By default, MANUVAULT is pre-configured to run out of the box in standalone demo mode with SQLite, JSON vector cosine similarity, and zero external API dependencies:

```ini
DEBUG=True
DB_ENGINE=sqlite
VECTOR_BACKEND=json
EMBEDDING_PROVIDER=fake
EMBEDDING_DIM=384
MIN_SIMILARITY=0.25
STRONG_SIMILARITY=0.45
LLM_PROVIDER=extractive
FACE_MATCH_THRESHOLD=0.5
ALLOW_ADMIN_SIGNUP=true
```

*(To use PostgreSQL + pgvector, start Docker `docker compose up -d` and run `python manage.py setup_postgres`, or set `DB_ENGINE=postgres` and `VECTOR_BACKEND=pgvector` in `.env`)*.

### 4.4 PostgreSQL Quick Setup (Optional)
If you want to run with PostgreSQL 16 and pgvector:
```bash
# 1. Start the pgvector container
docker compose up -d

# 2. Automated PostgreSQL setup (creates DB, updates .env, applies VectorExtension, migrates & seeds data)
python manage.py setup_postgres
```

### 4.5 Initialize Database & Models (SQLite Demo Mode)

```bash
# Apply database migrations (executes pgvector VectorExtension on PostgreSQL)
python manage.py migrate

# Download the 7 face-api.js model weights into static/models/
python manage.py download_face_models

# Create demo accounts with known rehearsal backup PINs
python manage.py create_demo_users

# Seed official machines and index the 3 manuals
python manage.py seed_manuals

# Verify system readiness with pre-flight diagnostics
python manage.py preflight

# Start the local development server
python manage.py runserver
```

Open your browser to: **`http://127.0.0.1:8000/`** (or `http://localhost:8000/`).

---

## 5. Pre-Configured Demo Accounts

For quick rehearsal and presentation, `create_demo_users` creates three accounts with deterministic credentials:

| Role | Username | Password | Backup PIN | Default Home URL |
|---|---|---|---|---|
| **ADMIN** | `admin` | `admin123` | `adm001` | `/admin-panel/` |
| **ENGINEER** | `engineer` | `engineer123` | `eng001` | `/assistant/` |
| **SUPERVISOR** | `supervisor` | `supervisor123` | `sup001` | `/supervisor/` |

Technicians can also enroll fresh face profiles via the **`/signup/`** page.

---

## 6. Full Hackathon Demo Script (Step by Step)

### Scenario (a): Ask a Supported Question
1. Sign in as Engineer (`engineer` / `eng001`). You are redirected to `/assistant/`.
2. Notice that the query box is disabled until an equipment machine is selected.
3. Click the **HP-200** machine card.
   - The safety banner lights up: *"RETRIEVAL LOCK ACTIVE: HP-200"*.
4. Click the quick demo pill: *"What are the daily inspection items for HP-200 before each shift?"* and click **Submit Query**.
5. **Observe:**
   - Status badge turns green: **Answered**.
   - Evidence meter displays **Strong / Partial Evidence** with confidence score tooltip.
   - Citations appear in the answer as interactive chips: `[S1]`, `[S2]`.
   - The **Maintenance Action Card** highlights sequential steps and cautions.
   - Click a citation chip or click **Open Page 2** on a source card to view the PDF opened directly at the physical cited page in the modal!

### Scenario (b): Multi-Manual Synthesis Across the Same Machine
1. In the HP-200 assistant, ask:
   *"What is the procedure for pre-cycle guard confirmation and 50 operating hours filter inspection on HP-200?"*
2. **Observe:**
   - The blue **Multiple Manuals** badge appears.
   - The system retrieves and cites both `HP-OPS-01` (Operations) and `HP-MNT-01` (Maintenance) in the same grounded answer.

### Scenario (c): Hard Isolation Lock (Cross-Machine Isolation)
1. Keep **HP-200** selected.
2. Ask an inquiry whose answer only exists in the AC-90 air compressor manual:
   *"What is the replacement interval for the AC-90 AF-10 inlet-filter?"*
3. **Observe:**
   - The system detects the cross-machine mention and strictly refuses to retrieve AC-90 manuals.
   - A clear isolation warning is attached:
     > *"Note: Your question mentions Air compressor (M-AC90), but you selected Hydraulic forming press (M-HP200). Only Hydraulic forming press (M-HP200) manuals were searched."*

### Scenario (d): Unanswerable Query (Refusal to Guess)
1. Select **HP-200** and ask:
   *"What is the replacement part number for the main spindle internal bearing?"*
2. **Observe:**
   - The LLM is bypassed. Status turns amber: **Insufficient Evidence**.
   - Output: *"The available manuals for this machine do not contain enough information to answer this question."*
   - Refuses to invent part numbers or hallucinate specifications.

### Scenario (e): Role-Based Security Enforcement (Server-Enforced)
1. While logged in as Engineer, attempt to access the Admin Panel directly at `http://127.0.0.1:8000/admin-panel/`.
   - You are immediately redirected back to `/assistant/`.
2. Open DevTools or terminal and attempt to POST a manual upload to `/api/documents/`:
   ```bash
   curl -X POST http://127.0.0.1:8000/api/documents/ -d "document_id=HACK" -b "sessionid=..."
   ```
   - Server returns **403 Forbidden**. Engineers cannot upload or manage manuals.
3. Sign in as Admin (`admin` / `adm001`). Attempt to call `/api/ask/`.
   - Server returns **403 Forbidden** (Admin querying is blocked to keep audit logs clean).

### Scenario (f): Biometric Scan, Failures & Backup PIN
1. Go to `/login/`.
2. Enter username `engineer` on the Face Scan tab.
3. Cover the webcam or look away, and click **Authenticate with Face Scan**.
4. Observe the failure counter and distance calculation.
5. After 3 failed scan attempts, the system automatically reveals the **Backup PIN** tab.
6. Enter `eng001` and sign in successfully.
7. Log in as Admin (`admin` / `adm001`), navigate to the **Login Audit** tab, and view the complete audit trail showing timestamp, method (`FACE` vs `PIN`), match distance, and IP address.

### Scenario (g): Supervisor Knowledge Gap Radar
1. Sign in as Supervisor (`supervisor` / `sup001`). You are redirected to `/supervisor/`.
2. View the KPI cards: Total Inquiries, Answered, Documentation Gaps, and Plant Answer Rate %.
3. Inspect the **Documentation Coverage by Machine** visual stacked bars.
4. View the **Documentation Gap Alerts** list: repeated unanswered questions are aggregated with counts and a *"Suggest adding documentation"* trigger.
5. In the log table, toggle the **Gaps Only** switch to isolate unresolved questions. Click any row to open the offcanvas evidentiary audit drawer.

### Scenario (h): Admin Revision Labels & Live Automated Tests
1. In the Admin Panel (`/admin-panel/`), open the **Manuals & Revisions** tab.
2. Change the revision label dropdown for `HP-OPS-01` to `CURRENT`.
3. In your terminal, run the complete automated test suite:
   ```bash
   python manage.py test assistant
   ```
4. **Result:** `Ran 19 tests ... OK`.

---

## 7. Troubleshooting & Diagnostics

### 7.1 Face Models Missing
- **Symptom:** UI displays *"Biometric neural models not loaded"*.
- **Fix:** Run `python manage.py download_face_models`. Ensure the following 7 files are in `static/models/`:
  1. `tiny_face_detector_model-weights_manifest.json`
  2. `tiny_face_detector_model-shard1`
  3. `face_landmark_68_model-weights_manifest.json`
  4. `face_landmark_68_model-shard1`
  5. `face_recognition_model-weights_manifest.json`
  6. `face_recognition_model-shard1`
  7. `face_recognition_model-shard2`

### 7.2 Camera Permissions & Secure Context
- Modern web browsers require a secure origin (`HTTPS` or `http://localhost` / `http://127.0.0.1`) to access webcams via `navigator.mediaDevices.getUserMedia`.
- Always access the application via `http://localhost:8000/` or `http://127.0.0.1:8000/`.

### 7.3 Embedding Dimension Mismatch
- If you switch from `fake` (384-d) or `local` (384-d) to `openai` (`text-embedding-3-small`, 1536-d), update `EMBEDDING_DIM=1536` in `.env` and run:
  ```bash
  python manage.py reindex_all
  ```

### 7.4 LLM Credentials Missing or Endpoint Down
- If `LLM_PROVIDER=openai` is set but the API key is missing or OpenAI times out, MANUVAULT catches the failure automatically, executes the `ExtractiveFallbackLLMClient`, and adds a **Degraded Mode** badge to the response without throwing an exception or returning a 500 error.

---

## 8. Judge Talking Points (Why MANUVAULT Wins)

1. **Safety Isolation as an Architectural Guarantee:**
   In manufacturing, applying an air compressor maintenance step to a 200-ton hydraulic forming press causes real-world equipment failure. Ordinary chatbots treat all indexed PDFs as one large semantic soup. MANUVAULT locks retrieval to the selected machine at the database query level AND validates every returned passage in Python before the LLM ever sees it.
2. **Evidence-First Refusal Gate:**
   Generic chatbots are incentivized to provide an answer even when documentation is absent, frequently inventing part numbers or inspection intervals. MANUVAULT evaluates similarity against calibrated thresholds; if evidence is insufficient, it refuses to guess.
3. **Structured Maintenance Action Cards:**
   Technicians on the shop floor do not have time to read essay responses. MANUVAULT parses responses into structured action cards containing numbered steps, highlighted caution warnings, operating thresholds, and frequencies—each cited to the original PDF page.
4. **Knowledge Gap Radar for Supervisors:**
   Every unanswered technician query is an alert that the equipment documentation is incomplete. MANUVAULT turns failed queries into a supervisory intelligence asset, aggregating repeated gaps so documentation engineers can update manuals.
5. **Resilient Dual-Factor Biometric Security:**
   Technicians log in via fast, client-side face recognition with eye-blink liveness verification. In harsh plant conditions (grease, steam, poor lighting), single-use deterministic backup PINs ensure zero workflow disruption while maintaining strict access control.

