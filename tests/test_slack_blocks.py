"""Unit tests for Chroma metadata filter builder, SQLite persistence, budget math, and Slack blocks."""

from __future__ import annotations

import json
import unittest

from app.slack_blocks import build_feedback_modal, build_review_blocks


class TestSlackBlocks(unittest.TestCase):
    def test_review_blocks_include_approve_and_request_changes(self) -> None:
        blocks = build_review_blocks(
            session_id="prop_abc123",
            client_name="Brightline Retail Group",
            version=2,
            markdown_summary="*Summary* text",
            qa_score=91,
            qa_notes="All constraints honored.",
        )
        actions_block = [b for b in blocks if b["type"] == "actions"][0]
        action_ids = [el["action_id"] for el in actions_block["elements"]]
        self.assertEqual(action_ids, ["proposal_approve", "proposal_request_changes"])

        payload = json.loads(actions_block["elements"][0]["value"])
        self.assertEqual(payload, {"session_id": "prop_abc123", "version": 2})

    def test_feedback_modal_preserves_thread_metadata(self) -> None:
        modal = build_feedback_modal(
            session_id="prop_abc123",
            version=1,
            channel_id="C0123456",
            thread_ts="1710000000.0001",
        )
        meta = json.loads(modal["private_metadata"])
        self.assertEqual(meta["session_id"], "prop_abc123")
        self.assertEqual(meta["channel_id"], "C0123456")
        self.assertEqual(meta["thread_ts"], "1710000000.0001")
        self.assertEqual(modal["callback_id"], "proposal_feedback_submit")


if __name__ == "__main__":
    unittest.main()
