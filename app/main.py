"""FastAPI server exposing RAG search, multi-agent proposal workflows, HITL review, DOCX downloads, and Slack routes."""

from __future__ import annotations

import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app import __version__
from app.config import settings
from app.db import StateStore
from app.docx_generator import generate_and_record_docx
from app.llm import LLMConfigurationError
from app.orchestrator import ProposalOrchestrator
from app.rag import ChromaVectorStore
from app.slack_bot import SlackProposalService

logger = logging.getLogger(__name__)
logging.basicConfig(level=settings.log_level)


store = StateStore()
vector_store = ChromaVectorStore()
slack_service = SlackProposalService(store=store)
orchestrator = slack_service.orchestrator


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.ensure_directories()
    if settings.slack_enable_socket_mode and settings.slack_configured and settings.slack_app_token:
        threading.Thread(target=slack_service.start_socket_mode, daemon=True).start()
        logger.info("Started Slack Socket Mode listener in background thread.")
    yield


app = FastAPI(
    title="empowrd.ai Proposal Copilot API",
    version=__version__,
    description=(
        "Multi-agent RAG proposal generator using Python 3.11+, FastAPI, Groq (or xAI Grok), "
        "ChromaDB with metadata filtering, SQLite state persistence, python-docx, and Slack SDK HITL delivery."
    ),
    lifespan=lifespan,
)


# ---- Request Models ----

class IngestRequest(BaseModel):
    reset: bool = False


class CreateSessionRequest(BaseModel):
    title: str = Field(default="Brightline Retail Group Proposal")
    client_name: str = Field(default="Brightline Retail Group")
    industry: str = Field(default="retail")
    transcript_text: str | None = Field(default=None)
    use_sample_transcript: bool = Field(default=True)
    slack_channel_id: str | None = Field(default=None)
    slack_thread_ts: str | None = Field(default=None)


class RunPipelineRequest(BaseModel):
    human_feedback: str | None = None
    post_to_slack: bool = False


class HumanReviewRequest(BaseModel):
    reviewer: str = Field(default="consultant")
    action: Literal["approve", "request_changes"]
    feedback: str = Field(default="")
    source: Literal["api", "slack"] = "api"
    deliver_to_slack: bool = True
    post_back_to_slack: bool = True


# ---- Health & RAG Endpoints ----

@app.get("/health")
def health() -> dict[str, Any]:
    rag_status: dict[str, Any]
    try:
        rag_status = vector_store.get_stats()
    except Exception as exc:
        rag_status = {"error": str(exc)}

    return {
        "status": "ok",
        "version": __version__,
        "llm_provider": settings.llm_provider,
        "llm_configured": settings.llm_configured,
        "slack_configured": settings.slack_configured,
        "sqlite_db_path": str(settings.sqlite_db_path),
        "rag": rag_status,
    }


@app.post("/api/rag/ingest")
def ingest_documents(req: IngestRequest) -> dict[str, Any]:
    return vector_store.ingest_directory(settings.data_dir, reset=req.reset)


@app.get("/api/rag/search")
def search_rag(
    q: str = Query(..., min_length=2),
    source_type: Literal["transcript", "proposal"] | None = Query(default=None),
    industry: str | None = Query(default=None),
    section: str | None = Query(default=None),
    max_budget_usd: int | None = Query(default=None, ge=0),
    n_results: int = Query(default=5, ge=1, le=15),
) -> dict[str, Any]:
    hits = vector_store.search(
        query=q,
        n_results=n_results,
        source_type=source_type,
        industry=industry,
        section=section,
        max_budget_usd=max_budget_usd,
    )
    return {"query": q, "count": len(hits), "hits": hits}


@app.get("/api/rag/benchmarks")
def get_benchmarks(industry: str | None = Query(default=None)) -> dict[str, Any]:
    return vector_store.get_budget_benchmarks(industry=industry)


# ---- Session & Multi-Agent Workflow Endpoints ----

@app.post("/api/sessions", status_code=201)
def create_session(req: CreateSessionRequest) -> dict[str, Any]:
    transcript_path: str | None = None
    transcript_text = (req.transcript_text or "").strip()

    if not transcript_text and req.use_sample_transcript:
        sample = settings.data_dir / "transcripts" / "client_transcript.txt"
        if not sample.exists():
            raise HTTPException(status_code=404, detail=f"Sample transcript not found at {sample}")
        transcript_text = sample.read_text(encoding="utf-8")
        transcript_path = str(sample)

    if not transcript_text:
        raise HTTPException(status_code=400, detail="Provide transcript_text or set use_sample_transcript=true.")

    return store.create_session(
        title=req.title,
        client_name=req.client_name,
        industry=req.industry,
        transcript_path=transcript_path,
        transcript_text=transcript_text,
        slack_channel_id=req.slack_channel_id,
        slack_thread_ts=req.slack_thread_ts,
    )


@app.get("/api/sessions")
def list_sessions(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    items = store.list_sessions(status=status, limit=limit)
    return {"count": len(items), "sessions": items}


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    bundle = store.get_session_bundle(session_id)
    if not bundle:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")
    return bundle


@app.post("/api/sessions/{session_id}/run")
def run_pipeline(session_id: str, req: RunPipelineRequest) -> dict[str, Any]:
    if not store.get_session(session_id):
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")
    try:
        result = orchestrator.run_draft_pipeline(session_id, human_feedback=req.human_feedback)
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    slack_msg: dict[str, Any] | None = None
    if req.post_to_slack:
        qa = result["quality_review"]
        slack_msg = slack_service.post_draft_for_review(
            session_id=session_id,
            qa_score=qa["score"],
            qa_notes=qa["summary_for_human"],
        )
    result["slack_message"] = slack_msg
    return result


@app.post("/api/sessions/{session_id}/review")
def submit_human_review(session_id: str, req: HumanReviewRequest) -> dict[str, Any]:
    if not store.get_session(session_id):
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")

    try:
        if req.action == "approve":
            return slack_service.handle_approval_action(
                session_id=session_id,
                reviewer=req.reviewer,
                source=req.source,
                deliver_to_slack=req.deliver_to_slack,
            )

        if not req.feedback.strip():
            raise HTTPException(status_code=400, detail="feedback is required when action='request_changes'.")
        return slack_service.handle_feedback_submission(
            session_id=session_id,
            reviewer=req.reviewer,
            feedback=req.feedback.strip(),
            source=req.source,
            post_back_to_slack=req.post_back_to_slack,
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/docx")
def create_docx_artifact(session_id: str, version: int | None = Query(default=None)) -> dict[str, Any]:
    try:
        return generate_and_record_docx(store=store, session_id=session_id, version=version)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: str) -> FileResponse:
    artifact = store.get_artifact(artifact_id)
    if not artifact:
        raise HTTPException(status_code=404, detail=f"Artifact not found: {artifact_id}")

    path = Path(artifact["file_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Generated .docx file missing on disk.")

    return FileResponse(
        path=path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=artifact["filename"],
    )


# ---- Slack HTTP Endpoints (Events API + Interactivity alternative to Socket Mode) ----

@app.post("/api/slack/events")
async def slack_events(request: Request, background_tasks: BackgroundTasks) -> JSONResponse:
    raw_body = await request.body()
    payload = json.loads(raw_body.decode("utf-8"))

    # URL verification challenge during Slack App setup
    if payload.get("type") == "url_verification":
        return JSONResponse({"challenge": payload.get("challenge")})

    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")
    if not slack_service.verify_signature(raw_body, timestamp, signature):
        raise HTTPException(status_code=401, detail="Invalid Slack request signature.")

    event = payload.get("event") or {}
    if event.get("type") == "app_mention":
        background_tasks.add_task(slack_service.handle_app_mention, event)

    return JSONResponse({"ok": True})


@app.post("/api/slack/interactions")
async def slack_interactions(request: Request) -> JSONResponse:
    raw_body = await request.body()
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")
    if not slack_service.verify_signature(raw_body, timestamp, signature):
        raise HTTPException(status_code=401, detail="Invalid Slack request signature.")

    form = await request.form()
    payload_str = str(form.get("payload", "{}"))
    payload = json.loads(payload_str)
    slack_service.handle_interactive_payload(payload)
    return JSONResponse({"ok": True})
