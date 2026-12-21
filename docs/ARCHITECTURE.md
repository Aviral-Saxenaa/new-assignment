# Architecture & Technology Justification

## System Goal
An internal **Proposal Copilot** for **empowrd.ai** that ingests client discovery call transcripts and past client proposals, coordinates **4 specialized AI agents**, supports **Human-in-the-Loop (HITL)** approval and revision cycles via **Slack Bot (Block Kit + Socket Mode)** and **FastAPI**, persists all state across sessions, and delivers polished **`.docx` proposals** directly to Slack and via HTTP download.

---

## Tech Stack Decisions & Justifications

### 1. Python 3.11+
Strong ecosystem for AI/LLM orchestration, native `asyncio` support for FastAPI and Slack Socket Mode, crisp typing (`from __future__ import annotations`, `TypedDict`, Pydantic v2), and first-class `python-docx` and `chromadb` SDKs.

### 2. Vector Database: **ChromaDB** (over pgvector / Qdrant)
- **Why ChromaDB:** Zero-infrastructure embedded persistent store (`chromadb.PersistentClient`) running inside the same Python process, requiring no separate Docker service during local development or evaluation.
- **Metadata Filtering:** Native structured `where` filters (`$and`, `$eq`, `$lte`, `$in`) across `source_type` (`"transcript"` | `"proposal"`), `industry`, `client_name`, `section`, `budget_usd`, and `year`.
- **Trade-off & Migration Path:** Ideal for hundreds to tens of thousands of proposal/transcript chunks. At enterprise multi-tenant scale (millions of vectors or high concurrent writes), migrating the `VectorStore` repository wrapper to **Qdrant** or **pgvector** only requires swapping one module (`app/rag.py`).

### 3. Structured State DB: **SQLite** (over PostgreSQL)
- **Why SQLite:** Single-file, ACID-compliant, zero-daemon relational persistence with Python standard library `sqlite3` (WAL mode + foreign keys enabled). Survives process restarts across sessions with zero setup friction.
- **What it persists:**
  - `sessions` (client, Slack channel/thread, status: `drafting` → `awaiting_review` → `changes_requested` → `approved` → `delivered`)
  - `agent_runs` (agent name, inputs, tool calls, outputs, latency, timestamp)
  - `draft_versions` (versioned structured proposal JSON + markdown snapshot)
  - `review_events` (human reviewer, action `approve` | `request_changes`, feedback notes)
  - `artifacts` (generated `.docx` file path, size, SHA-256, Slack file ID / permalink)
- **Trade-off & Migration Path:** Best for single-node deployments and small teams. If scaling to horizontally replicated FastAPI workers behind a load balancer, migrate to **PostgreSQL** via connection pooling while keeping the exact same schema.

### 4. Web Framework: **FastAPI** (over Flask)
- Native Pydantic v2 request/response validation, auto-generated OpenAPI docs (`/docs`), clean async support for non-blocking Slack event acknowledgments (Slack requires HTTP 200 within 3 seconds), and straightforward background task execution for multi-agent runs.

### 5. LLM API: **Groq (`groq` SDK)** + Local Embeddings
- Fast tool-calling and structured JSON generation using `llama-3.3-70b-versatile` on Groq (free tier available).
- Because Groq serves LLM inference (not embeddings), **ChromaDB's built-in local ONNX embedding model (`all-MiniLM-L6-v2`)** handles vector embeddings locally — zero extra embedding API key required.
- Isolated behind `app/llm.py` so switching to **xAI Grok** (`https://api.x.ai/v1`), OpenAI, or Ollama only requires changing environment config.

### 6. Slack Integration: **Slack SDK (`slack_sdk`)**
- Full **Bot** implementation (not an incoming webhook):
  - `SocketModeClient` for bidirectional interactive events (`app_mention`, `/proposal`, Block Kit button clicks: **Approve & Generate DOCX** / **Request Changes**).
  - `WebClient` for threaded status updates, modal feedback forms, and **`files_upload_v2`** to attach the real generated `.docx` directly to the Slack thread.

### 7. Document Generation: **`python-docx`**
- Programmatically builds formatted `.docx` proposals with custom cover page, executive summary, key tensions/assumptions table, phased solution architecture, timeline table, dual-option budget table ($50k core vs expanded phase), exclusions, and next steps.

---

## Multi-Agent Architecture (4 Agents)

| Agent | Responsibility | RAG Filter / Tools |
|---|---|---|
| **1. Discovery Analyst** | Extracts client context, pain points, stakeholders, budget tension ($50k stated vs $120k discussed), timeline tension (Q3 target vs Q4 fallback), mandatory integrations (QuickBooks, Shopify), and constraints (preserve Raj's existing system). | `search_documents(source_type="transcript")` |
| **2. Solution Architect** | Benchmarks scope, timelines, and pricing against relevant past proposals using metadata filtering; designs phased architecture options (Option A: $50k Core / Option B: Expanded Phase). | `search_documents(source_type="proposal", industry=...)`, `get_budget_benchmarks` |
| **3. Proposal Writer** | Synthesizes structured, client-ready proposal JSON + prose, explicitly honoring Discovery constraints and incorporating human feedback on revision rounds. | `save_draft_version` |
| **4. Quality Reviewer** | Audits draft against every client constraint, checks budget arithmetic, verifies integration coverage, flags scope risks or unstated assumptions, and approves or triggers an internal rewrite before HITL review. On human approval, invokes `generate_proposal_docx` and `send_slack_file`. | `generate_proposal_docx`, `send_slack_file` |

---

## Human-in-the-Loop (HITL) State Machine

```text
created
  └─▶ running_agents (Discovery -> Architect -> Writer -> Reviewer)
        └─▶ awaiting_review (Posted to Slack thread with Block Kit + Web API)
              ├── [Request Changes + feedback] ─▶ changes_requested ─▶ running_agents (v+1)
              └── [Approve] ─▶ approved ─▶ generating_docx ─▶ delivered (Slack files_upload_v2)
```
