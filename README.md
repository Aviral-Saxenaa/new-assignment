# empowrd.ai Proposal Copilot

A **Python 3.11+** multi-agent RAG application that turns client discovery transcripts and historical proposals into reviewed, executive-ready **`.docx` proposals** with **Slack Bot Human-in-the-Loop (HITL)** approval and file delivery.

---

## Tech Stack

| Layer | Technology | Justification |
|---|---|---|
| **Runtime** | Python 3.11+ | Native typing, async FastAPI, first-class AI/RAG/DOCX ecosystem |
| **LLM API** | **Groq** (`groq` SDK, `llama-3.3-70b-versatile`) — optional **xAI Grok** (`LLM_PROVIDER=xai`) | Fast function/tool calling & structured JSON; isolated behind `app/llm.py` |
| **Vector DB** | **ChromaDB** (persistent, `all-MiniLM-L6-v2` local embeddings) | Zero external server, native `$and`/`$eq`/`$lte` metadata filtering, no extra embedding API key |
| **State DB** | **SQLite** (WAL mode, foreign keys) | Single-file ACID persistence across sessions, drafts, reviews, agent traces & artifacts |
| **API Server** | **FastAPI** + Uvicorn | Pydantic v2 validation, OpenAPI docs (`/docs`), non-blocking Slack ack handling |
| **Document Gen** | **`python-docx`** | Branded cover page, styled timeline & dual-option budget tables, headers/footers |
| **Slack Bot** | **`slack_sdk`** (Socket Mode + WebClient `files_upload_v2`) | Real interactive bot with Block Kit Approve / Request Changes modal + `.docx` upload |

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for full architecture decisions and migration paths.

---

## Multi-Agent Pipeline (4 Agents)

1. **Discovery Analyst** (`app/agents/discovery_analyst.py`) — RAG-filters `source_type="transcript"` to extract pain points, stakeholder disagreements ($50k vs $120k, Q3 vs Q4), mandatory integrations, and constraints (preserve Raj's existing system).
2. **Solution Architect** (`app/agents/solution_architect.py`) — RAG-filters `source_type="proposal"` + `industry` and runs `get_budget_benchmarks` to design **Option A (Core ~$50k)** and **Option B (Expanded)** grounded in past proposals.
3. **Proposal Writer** (`app/agents/proposal_writer.py`) — Produces structured `ProposalDraft` JSON + Slack-ready summary and applies human feedback on every revision round (`v2+`).
4. **Quality Reviewer** (`app/agents/quality_reviewer.py`) — Deterministically verifies line-item budget arithmetic in Python and audits constraints/tensions before pausing for human review.

---

## Setup & Keys

### 1. Install dependencies
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 2. Configure API keys in `.env`
- **`GROQ_API_KEY`**: Create at [console.groq.com/keys](https://console.groq.com/keys) *(or set `LLM_PROVIDER=xai` and `XAI_API_KEY` from [console.x.ai](https://console.x.ai))*.
- **Slack Bot credentials** from [api.slack.com/apps](https://api.slack.com/apps):
  - `SLACK_SIGNING_SECRET` (**Basic Information → App Credentials**)
  - `SLACK_BOT_TOKEN` (`xoxb-...`, scopes: `app_mentions:read`, `chat:write`, `files:write`, `commands`, `channels:history`, `im:history`)
  - `SLACK_APP_TOKEN` (`xapp-...`, enable **Socket Mode** with `connections:write`)
  - `SLACK_DEFAULT_CHANNEL_ID` (target channel ID, invite bot via `/invite @your-bot-name`)

### 3. Ingest documents into ChromaDB (2 RAG sources)
```bash
python -m scripts.ingest --reset
```
Indexes **1 client transcript** (`data/transcripts/client_transcript.txt`) and **10 past proposals** (`data/proposals/*.txt`) → **93 metadata-tagged chunks**.

### 4. Run the FastAPI server
```bash
uvicorn app.main:app --reload --port 8000
```
Interactive OpenAPI docs: `http://localhost:8000/docs`

### 5. Run the Slack Bot (Socket Mode)
```bash
python -m app.slack_bot
```
(Or set `SLACK_ENABLE_SOCKET_MODE=true` in `.env` to run it inside the FastAPI lifespan.)

### Or run with Docker
```bash
docker compose up --build
```

---

## Key API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Check LLM, Slack, SQLite, and ChromaDB status |
| `POST` | `/api/rag/ingest` | Ingest transcripts + past proposals into ChromaDB |
| `GET` | `/api/rag/search?q=...&source_type=proposal&industry=retail` | Metadata-filtered vector search |
| `GET` | `/api/rag/benchmarks?industry=retail` | Proposal cost benchmarks from corpus metadata |
| `POST` | `/api/sessions` | Create a new proposal session (defaults to Brightline transcript) |
| `POST` | `/api/sessions/{id}/run` | Run 4-agent pipeline (`post_to_slack: true` sends Block Kit card) |
| `POST` | `/api/sessions/{id}/review` | HITL `approve` (generates `.docx` + Slack upload) or `request_changes` (runs `v+1`) |
| `GET` | `/api/artifacts/{artifact_id}/download` | Download generated `.docx` proposal |
| `POST` | `/api/slack/events` | Slack Events API webhook (`url_verification` + `app_mention`) |
| `POST` | `/api/slack/interactions` | Slack Block Kit buttons & revision modal handler |

---

## Running Tests
```bash
pytest -v
```
