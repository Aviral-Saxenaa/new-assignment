"""Slack SDK Bot (Socket Mode + WebClient files_upload_v2 + Block Kit HITL handlers)."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from app.config import settings
from app.db import StateStore
from app.docx_generator import generate_and_record_docx
from app.orchestrator import ProposalOrchestrator
from app.slack_blocks import build_feedback_modal, build_review_blocks, build_status_blocks

logger = logging.getLogger(__name__)


class SlackProposalService:
    """High-level Slack Bot service handling review posting, HITL actions, and DOCX file upload."""

    def __init__(
        self,
        *,
        store: StateStore | None = None,
        orchestrator: ProposalOrchestrator | None = None,
    ) -> None:
        self.store = store or StateStore()
        self.orchestrator = orchestrator or ProposalOrchestrator(
            store=self.store,
            on_generate_docx=self._tool_generate_docx,
            on_send_slack_file=self.upload_proposal_docx,
        )
        self._web_client = None
        self._verifier = None

    def _tool_generate_docx(self, session_id: str, version: int) -> dict[str, Any]:
        return generate_and_record_docx(store=self.store, session_id=session_id, version=version)

    def _get_web_client(self):
        if self._web_client is not None:
            return self._web_client
        if not settings.slack_configured:
            raise RuntimeError(
                "SLACK_BOT_TOKEN is not configured (expected xoxb-...). Check .env."
            )
        from slack_sdk import WebClient

        self._web_client = WebClient(token=settings.slack_bot_token)
        return self._web_client

    def verify_signature(self, body: bytes, timestamp: str, signature: str) -> bool:
        """Verify incoming Slack HTTP webhook/interactivity signature."""
        if not settings.slack_signing_secret:
            return False
        if self._verifier is None:
            from slack_sdk.signature import SignatureVerifier

            self._verifier = SignatureVerifier(settings.slack_signing_secret)
        return self._verifier.is_valid(body=body, timestamp=timestamp, signature=signature)

    def post_message(
        self,
        *,
        channel_id: str,
        text: str,
        blocks: list[dict[str, Any]] | None = None,
        thread_ts: str | None = None,
    ) -> dict[str, Any]:
        client = self._get_web_client()
        kwargs: dict[str, Any] = {"channel": channel_id, "text": text}
        if blocks:
            kwargs["blocks"] = blocks
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
        resp = client.chat_postMessage(**kwargs)
        return resp.data  # type: ignore[return-value]

    def post_draft_for_review(
        self,
        *,
        session_id: str,
        channel_id: str | None = None,
        thread_ts: str | None = None,
        qa_score: int | None = None,
        qa_notes: str = "",
    ) -> dict[str, Any]:
        """Post the latest draft version to Slack with Approve / Request Changes Block Kit buttons."""
        session = self.store.get_session(session_id)
        draft = self.store.get_draft_version(session_id)
        if not session or not draft:
            raise ValueError(f"Session or draft missing for {session_id}")

        target_channel = channel_id or session.get("slack_channel_id") or settings.slack_default_channel_id
        if not target_channel:
            raise ValueError("No Slack channel_id provided or set in SLACK_DEFAULT_CHANNEL_ID.")

        target_thread = thread_ts or session.get("slack_thread_ts")
        blocks = build_review_blocks(
            session_id=session_id,
            client_name=session["client_name"],
            version=int(draft["version"]),
            markdown_summary=draft["markdown_summary"],
            qa_score=qa_score,
            qa_notes=qa_notes or draft.get("review_notes", ""),
        )
        res = self.post_message(
            channel_id=target_channel,
            text=f"Proposal draft v{draft['version']} ready for review: {session['client_name']}",
            blocks=blocks,
            thread_ts=target_thread,
        )
        ts = target_thread or str(res.get("ts", ""))
        self.store.update_session(
            session_id,
            slack_channel_id=target_channel,
            slack_thread_ts=ts,
        )
        return {"channel_id": target_channel, "thread_ts": ts, "message_ts": res.get("ts")}

    def upload_proposal_docx(
        self,
        session_id: str,
        artifact_id: str,
        comment: str = "Approved proposal attached (.docx).",
    ) -> dict[str, Any]:
        """Deliver a generated .docx artifact to Slack using files_upload_v2."""
        session = self.store.get_session(session_id)
        artifact = self.store.get_artifact(artifact_id)
        if not session or not artifact:
            raise ValueError(f"Session or artifact missing ({session_id}, {artifact_id})")

        channel_id = session.get("slack_channel_id") or settings.slack_default_channel_id
        if not channel_id:
            raise ValueError("No Slack channel_id available for file delivery.")

        file_path = Path(artifact["file_path"])
        if not file_path.exists():
            raise FileNotFoundError(f"Artifact file not found: {file_path}")

        client = self._get_web_client()
        kwargs: dict[str, Any] = {
            "channel": channel_id,
            "file": str(file_path),
            "filename": artifact["filename"],
            "title": f"{session['client_name']} — Proposal v{artifact['version']}",
            "initial_comment": comment,
        }
        if session.get("slack_thread_ts"):
            kwargs["thread_ts"] = session["slack_thread_ts"]

        upload_resp = client.files_upload_v2(**kwargs)
        file_obj = (upload_resp.data or {}).get("file") or {}
        slack_file_id = file_obj.get("id")
        slack_permalink = file_obj.get("permalink")

        self.store.update_artifact_slack_info(
            artifact_id,
            slack_file_id=slack_file_id,
            slack_permalink=slack_permalink,
        )
        self.store.update_session(session_id, status="delivered")
        return {
            "delivered": True,
            "channel_id": channel_id,
            "slack_file_id": slack_file_id,
            "slack_permalink": slack_permalink,
        }

    def handle_approval_action(
        self,
        *,
        session_id: str,
        reviewer: str,
        source: str = "slack",
        deliver_to_slack: bool = True,
    ) -> dict[str, Any]:
        """Approve draft, generate .docx via python-docx, and optionally upload to Slack."""
        review_res = self.orchestrator.handle_human_review(
            session_id=session_id,
            reviewer=reviewer,
            source=source,
            action="approve",
            feedback="Approved for DOCX generation and delivery.",
        )
        version = int(review_res["version"])
        artifact = generate_and_record_docx(
            store=self.store,
            session_id=session_id,
            version=version,
        )

        delivery: dict[str, Any] | None = None
        if deliver_to_slack and settings.slack_configured:
            session = self.store.get_session(session_id)
            if session and (session.get("slack_channel_id") or settings.slack_default_channel_id):
                delivery = self.upload_proposal_docx(
                    session_id=session_id,
                    artifact_id=artifact["id"],
                    comment=f":white_check_mark: Approved by *{reviewer}*. Final proposal `.docx` attached (v{version}).",
                )
        return {"review": review_res["review_event"], "artifact": artifact, "slack_delivery": delivery}

    def handle_feedback_submission(
        self,
        *,
        session_id: str,
        reviewer: str,
        feedback: str,
        source: str = "slack",
        post_back_to_slack: bool = True,
    ) -> dict[str, Any]:
        """Record requested changes, run v+1 multi-agent pipeline, and repost review card."""
        session = self.store.get_session(session_id)
        if post_back_to_slack and settings.slack_configured and session and session.get("slack_channel_id"):
            self.post_message(
                channel_id=session["slack_channel_id"],
                thread_ts=session.get("slack_thread_ts"),
                text=f"Revision requested by {reviewer}. Running multi-agent pipeline...",
                blocks=build_status_blocks(
                    f"Changes requested by {reviewer}",
                    f"Re-running Discovery → Architect → Writer → QA with feedback:\n> {feedback}",
                ),
            )

        res = self.orchestrator.handle_human_review(
            session_id=session_id,
            reviewer=reviewer,
            source=source,
            action="request_changes",
            feedback=feedback,
        )
        pipeline = res["pipeline"]
        slack_msg: dict[str, Any] | None = None
        if post_back_to_slack and settings.slack_configured:
            qa = pipeline["quality_review"]
            slack_msg = self.post_draft_for_review(
                session_id=session_id,
                qa_score=qa["score"],
                qa_notes=qa["summary_for_human"],
            )
        return {"review": res["review_event"], "pipeline": pipeline, "slack_message": slack_msg}

    def handle_interactive_payload(self, payload: dict[str, Any]) -> None:
        """Process Slack Block Kit button clicks and modal submissions."""
        ptype = payload.get("type")
        user_info = payload.get("user") or {}
        reviewer = user_info.get("username") or user_info.get("name") or user_info.get("id") or "slack_user"

        if ptype == "block_actions":
            actions = payload.get("actions") or []
            if not actions:
                return
            action = actions[0]
            action_id = action.get("action_id")
            val = json.loads(action.get("value") or "{}")
            session_id = str(val.get("session_id", ""))
            version = int(val.get("version", 1))
            channel_id = str((payload.get("channel") or {}).get("id", ""))
            thread_ts = str(((payload.get("message") or {}).get("thread_ts")) or ((payload.get("message") or {}).get("ts")) or "")

            if action_id == "proposal_approve":
                threading.Thread(
                    target=self.handle_approval_action,
                    kwargs={"session_id": session_id, "reviewer": reviewer, "source": "slack"},
                    daemon=True,
                ).start()
            elif action_id == "proposal_request_changes":
                modal = build_feedback_modal(
                    session_id=session_id,
                    version=version,
                    channel_id=channel_id,
                    thread_ts=thread_ts,
                )
                self._get_web_client().views_open(
                    trigger_id=payload["trigger_id"],
                    view=modal,
                )

        elif ptype == "view_submission":
            view = payload.get("view") or {}
            if view.get("callback_id") != "proposal_feedback_submit":
                return
            meta = json.loads(view.get("private_metadata") or "{}")
            session_id = str(meta.get("session_id", ""))
            values = view.get("state", {}).get("values", {})
            feedback = values.get("feedback_block", {}).get("feedback_input", {}).get("value", "").strip()
            if feedback:
                threading.Thread(
                    target=self.handle_feedback_submission,
                    kwargs={"session_id": session_id, "reviewer": reviewer, "feedback": feedback, "source": "slack"},
                    daemon=True,
                ).start()

    def handle_app_mention(self, event: dict[str, Any]) -> None:
        """Start a new proposal workflow when someone @mentions the bot in Slack."""
        channel_id = str(event.get("channel", ""))
        thread_ts = str(event.get("thread_ts") or event.get("ts") or "")
        text = str(event.get("text", "")).strip()

        transcript_file = settings.data_dir / "transcripts" / "client_transcript.txt"
        transcript_text = transcript_file.read_text(encoding="utf-8") if transcript_file.exists() else text

        session = self.store.create_session(
            title="Client Proposal Draft",
            client_name="Brightline Retail Group",
            industry="retail",
            transcript_path=str(transcript_file) if transcript_file.exists() else None,
            transcript_text=transcript_text,
            slack_channel_id=channel_id,
            slack_thread_ts=thread_ts,
        )
        self.post_message(
            channel_id=channel_id,
            thread_ts=thread_ts,
            text=f"Started proposal session {session['id']}. Running 4-agent pipeline...",
            blocks=build_status_blocks(
                "Proposal Copilot Started",
                f"Session `{session['id']}` created. Coordinating Discovery → Architect → Writer → QA agents...",
            ),
        )
        pipeline = self.orchestrator.run_draft_pipeline(session["id"])
        qa = pipeline["quality_review"]
        self.post_draft_for_review(
            session_id=session["id"],
            channel_id=channel_id,
            thread_ts=thread_ts,
            qa_score=qa["score"],
            qa_notes=qa["summary_for_human"],
        )

    def start_socket_mode(self) -> None:
        """Run the persistent Slack Socket Mode bot listener."""
        if not settings.slack_app_token or not settings.slack_configured:
            raise RuntimeError("Both SLACK_BOT_TOKEN (xoxb-...) and SLACK_APP_TOKEN (xapp-...) are required for Socket Mode.")

        from slack_sdk.socket_mode import SocketModeClient
        from slack_sdk.socket_mode.request import SocketModeRequest
        from slack_sdk.socket_mode.response import SocketModeResponse

        sm_client = SocketModeClient(
            app_token=settings.slack_app_token,
            web_client=self._get_web_client(),
        )

        def _process(client: SocketModeClient, req: SocketModeRequest) -> None:
            client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
            try:
                if req.type == "events_api":
                    event = (req.payload or {}).get("event") or {}
                    if event.get("type") == "app_mention":
                        threading.Thread(target=self.handle_app_mention, args=(event,), daemon=True).start()
                elif req.type == "interactive":
                    self.handle_interactive_payload(req.payload or {})
                elif req.type == "slash_commands":
                    payload = req.payload or {}
                    fake_event = {
                        "channel": payload.get("channel_id"),
                        "text": payload.get("text", ""),
                        "ts": "",
                    }
                    threading.Thread(target=self.handle_app_mention, args=(fake_event,), daemon=True).start()
            except Exception as exc:
                logger.exception("Error processing Slack Socket Mode request: %s", exc)

        sm_client.socket_mode_request_listeners.append(_process)
        logger.info("Slack Socket Mode bot connected. Listening for mentions, /proposal, and Block Kit actions...")
        sm_client.connect()
        threading.Event().wait()


if __name__ == "__main__":
    logging.basicConfig(level=settings.log_level)
    SlackProposalService().start_socket_mode()
