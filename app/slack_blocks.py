"""Slack Block Kit builders for HITL proposal review cards and revision modals."""

from __future__ import annotations

import json
from typing import Any


def build_review_blocks(
    *,
    session_id: str,
    client_name: str,
    version: int,
    markdown_summary: str,
    qa_score: int | None = None,
    qa_notes: str = "",
) -> list[dict[str, Any]]:
    """Build interactive Block Kit message with Approve and Request Changes buttons."""
    # Slack section text limit is 3000 chars
    trimmed_summary = markdown_summary[:2800]
    qa_line = f"QA Score: *{qa_score}/100*" if qa_score is not None else "QA Audit complete"
    if qa_notes:
        qa_line += f" — {qa_notes[:300]}"

    action_value = json.dumps({"session_id": session_id, "version": version})
    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"Proposal Ready for Review: {client_name} (v{version})"[:150],
            },
        },
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": f"Session: `{session_id}`  |  {qa_line}"},
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": trimmed_summary},
        },
        {"type": "divider"},
        {
            "type": "actions",
            "block_id": f"review_actions_{session_id}_v{version}",
            "elements": [
                {
                    "type": "button",
                    "action_id": "proposal_approve",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "Approve & Generate DOCX"},
                    "value": action_value,
                },
                {
                    "type": "button",
                    "action_id": "proposal_request_changes",
                    "style": "danger",
                    "text": {"type": "plain_text", "text": "Request Changes"},
                    "value": action_value,
                },
            ],
        },
    ]


def build_feedback_modal(
    *,
    session_id: str,
    version: int,
    channel_id: str,
    thread_ts: str,
) -> dict[str, Any]:
    """Build Slack modal dialog capturing human revision feedback."""
    metadata = json.dumps(
        {
            "session_id": session_id,
            "version": version,
            "channel_id": channel_id,
            "thread_ts": thread_ts,
        }
    )
    return {
        "type": "modal",
        "callback_id": "proposal_feedback_submit",
        "private_metadata": metadata,
        "title": {"type": "plain_text", "text": "Request Changes"},
        "submit": {"type": "plain_text", "text": "Revise Draft"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"Provide feedback for *{session_id}* (current draft *v{version}*). "
                    "The multi-agent team will generate a revised version and post it back to the thread.",
                },
            },
            {
                "type": "input",
                "block_id": "feedback_block",
                "label": {"type": "plain_text", "text": "Requested changes"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "feedback_input",
                    "multiline": True,
                    "placeholder": {
                        "type": "plain_text",
                        "text": "e.g., Tighten Option A to exactly $49,500 and emphasize keeping Raj's existing system...",
                    },
                },
            },
        ],
    }


def build_status_blocks(title: str, message: str) -> list[dict[str, Any]]:
    """Simple crisp Block Kit status update for threaded Slack notifications."""
    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*{title}*\n{message}"},
        }
    ]
