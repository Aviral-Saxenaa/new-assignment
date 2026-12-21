"""Multi-agent orchestrator coordinating Discovery -> Architect -> Writer -> Reviewer + HITL loop."""

from __future__ import annotations

from typing import Any

from app.agents import (
    DiscoveryAnalystAgent,
    ProposalWriterAgent,
    QualityReviewerAgent,
    SolutionArchitectAgent,
)
from app.db import StateStore
from app.llm import LLMClient
from app.rag import ChromaVectorStore
from app.schemas import DiscoveryBrief, ProposalDraft, QualityReview, SolutionArchitecture
from app.tools import DocxCallback, SlackFileCallback, ToolRegistry


class ProposalOrchestrator:
    """Runs the 4-agent pipeline with SQLite persistence and human-in-the-loop revisions."""

    def __init__(
        self,
        *,
        store: StateStore | None = None,
        vector_store: ChromaVectorStore | None = None,
        llm: LLMClient | None = None,
        on_generate_docx: DocxCallback | None = None,
        on_send_slack_file: SlackFileCallback | None = None,
    ) -> None:
        self.store = store or StateStore()
        self.vector_store = vector_store or ChromaVectorStore()
        self.llm = llm or LLMClient()
        self.tools = ToolRegistry(
            store=self.store,
            vector_store=self.vector_store,
            on_generate_docx=on_generate_docx,
            on_send_slack_file=on_send_slack_file,
        )

        self.discovery_agent = DiscoveryAnalystAgent(self.llm, self.tools)
        self.architect_agent = SolutionArchitectAgent(self.llm, self.tools)
        self.writer_agent = ProposalWriterAgent(self.llm, self.tools)
        self.reviewer_agent = QualityReviewerAgent(self.llm, self.tools)

    def _log_run(self, session_id: str, version: int, result: Any, input_summary: str) -> None:
        self.store.record_agent_run(
            session_id=session_id,
            version=version,
            agent_name=result.agent_name,
            status="completed",
            input_summary=input_summary,
            output=result.data,
            tool_calls=result.tool_calls,
            latency_ms=result.latency_ms,
        )

    def run_draft_pipeline(
        self,
        session_id: str,
        *,
        human_feedback: str | None = None,
        max_internal_rewrites: int = 1,
    ) -> dict[str, Any]:
        """Execute all 4 agents sequentially, persist versioned state, and pause for human review."""
        session = self.store.get_session(session_id)
        if not session:
            raise ValueError(f"Session not found: {session_id}")

        next_version = int(session["current_version"]) + 1
        previous_row = self.store.get_draft_version(session_id)
        previous_draft = ProposalDraft.model_validate(previous_row["proposal"]) if previous_row else None

        self.store.update_session(session_id, status="running_agents")

        try:
            # 1. Discovery Analyst (RAG filter: source_type="transcript")
            disc_res = self.discovery_agent.run(
                client_name=session["client_name"],
                industry=session["industry"],
                transcript_text=session["transcript_text"],
                human_feedback=human_feedback,
            )
            self._log_run(session_id, next_version, disc_res, f"transcript analysis for {session['client_name']}")
            brief = DiscoveryBrief.model_validate(disc_res.data)

            # 2. Solution Architect (RAG filter: source_type="proposal", industry=...)
            arch_res = self.architect_agent.run(
                brief=brief,
                human_feedback=human_feedback,
            )
            self._log_run(session_id, next_version, arch_res, f"architecture & benchmarking ({brief.industry})")
            architecture = SolutionArchitecture.model_validate(arch_res.data)

            # 3. Proposal Writer + 4. Quality Reviewer (with internal rewrite pass if QA flags issues)
            reviewer_instructions: str | None = None
            draft: ProposalDraft | None = None
            markdown_summary = ""
            review: QualityReview | None = None

            for attempt in range(max_internal_rewrites + 1):
                writer_res = self.writer_agent.run(
                    brief=brief,
                    architecture=architecture,
                    version=next_version,
                    previous_draft=previous_draft if attempt == 0 else draft,
                    human_feedback=human_feedback,
                    reviewer_instructions=reviewer_instructions,
                )
                self._log_run(
                    session_id,
                    next_version,
                    writer_res,
                    f"draft v{next_version} attempt {attempt + 1}",
                )
                draft = ProposalDraft.model_validate(writer_res.data["draft"])
                markdown_summary = str(writer_res.data["markdown_summary"])

                review_res = self.reviewer_agent.run(
                    brief=brief,
                    draft=draft,
                    human_feedback=human_feedback,
                )
                self._log_run(
                    session_id,
                    next_version,
                    review_res,
                    f"QA audit v{next_version} attempt {attempt + 1}",
                )
                review = QualityReview.model_validate(review_res.data)
                if review.passed:
                    break
                reviewer_instructions = review.revision_instructions

            assert draft is not None and review is not None

            saved_draft = self.store.save_draft_version(
                session_id=session_id,
                version=next_version,
                proposal=draft.model_dump(),
                markdown_summary=markdown_summary,
                review_notes=review.summary_for_human,
                created_by_feedback=human_feedback,
            )
            self.store.update_session(session_id, status="awaiting_review", current_version=next_version)
            self.store.append_message(
                session_id=session_id,
                role="assistant",
                content=markdown_summary,
                metadata={"version": next_version, "qa_score": review.score, "qa_passed": review.passed},
            )

            return {
                "session_id": session_id,
                "version": next_version,
                "status": "awaiting_review",
                "draft": saved_draft,
                "quality_review": review.model_dump(),
                "discovery_brief": brief.model_dump(),
                "architecture": architecture.model_dump(),
            }

        except Exception as exc:
            self.store.update_session(session_id, status="failed")
            self.store.record_agent_run(
                session_id=session_id,
                version=next_version,
                agent_name="orchestrator",
                status="failed",
                input_summary="pipeline failure",
                error=str(exc),
            )
            raise

    def handle_human_review(
        self,
        *,
        session_id: str,
        reviewer: str,
        source: str,
        action: str,
        feedback: str = "",
    ) -> dict[str, Any]:
        """Record a human decision (approve | request_changes) and advance workflow."""
        session = self.store.get_session(session_id)
        if not session:
            raise ValueError(f"Session not found: {session_id}")

        current_version = int(session["current_version"])
        event = self.store.record_review_event(
            session_id=session_id,
            version=current_version,
            reviewer=reviewer,
            source=source,
            action=action,
            feedback=feedback,
        )
        self.store.append_message(
            session_id=session_id,
            role="user",
            content=f"[{action.upper()}] {feedback}".strip(),
            metadata={"reviewer": reviewer, "source": source, "version": current_version},
        )

        if action == "request_changes":
            pipeline_result = self.run_draft_pipeline(session_id, human_feedback=feedback)
            return {"review_event": event, "next_step": "awaiting_review", "pipeline": pipeline_result}

        # Approved: ready for DOCX generation and Slack files_upload_v2 delivery (Milestone 4)
        return {"review_event": event, "next_step": "approved", "version": current_version}
