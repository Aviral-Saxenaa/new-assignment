"""Unit tests for SQLite StateStore persistence and deterministic budget verification."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path


def _deps_available() -> bool:
    try:
        import pydantic  # noqa: F401
        import pydantic_settings  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(_deps_available(), "Requires pydantic & pydantic-settings installed")
class TestPersistenceAndMath(unittest.TestCase):
    def test_sqlite_persists_across_reopen(self) -> None:
        from app.db import StateStore

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            s1 = StateStore(db_path)
            created = s1.create_session(
                title="Brightline Proposal",
                client_name="Brightline Retail Group",
                industry="retail",
                transcript_text="Sample transcript text",
                slack_channel_id="C12345",
                slack_thread_ts="1700000000.1",
            )
            s1.save_draft_version(
                session_id=created["id"],
                version=1,
                proposal={"title": "Test", "client_name": "Brightline", "date_str": "May 2026", "executive_summary": "Hi"},
                markdown_summary="*Summary*",
                review_notes="Looks good",
            )
            s1.record_review_event(
                session_id=created["id"],
                version=1,
                reviewer="sarah",
                source="slack",
                action="request_changes",
                feedback="Tighten Option A budget",
            )

            # Reopen fresh instance to prove cross-session persistence
            s2 = StateStore(db_path)
            bundle = s2.get_session_bundle(created["id"])
            self.assertIsNotNone(bundle)
            assert bundle is not None
            self.assertEqual(bundle["session"]["status"], "changes_requested")
            self.assertEqual(bundle["latest_draft"]["version"], 1)
            self.assertEqual(len(bundle["review_events"]), 1)
            self.assertEqual(bundle["review_events"][0]["feedback"], "Tighten Option A budget")

    def test_budget_math_verification(self) -> None:
        from app.agents.quality_reviewer import verify_budget_math
        from app.schemas import BudgetLineItem, BudgetOption, ProposalDraft

        good = ProposalDraft(
            title="Test",
            client_name="Brightline",
            date_str="May 2026",
            executive_summary="Summary",
            budget_options=[
                BudgetOption(
                    option_name="Option A",
                    target_summary="Core",
                    total_cost_usd=50000,
                    line_items=[
                        BudgetLineItem(item="Sync engine", cost_usd=30000),
                        BudgetLineItem(item="Dashboard", cost_usd=20000),
                    ],
                )
            ],
        )
        ok, issues = verify_budget_math(good)
        self.assertTrue(ok)
        self.assertEqual(issues, [])

        bad = good.model_copy(deep=True)
        bad.budget_options[0].total_cost_usd = 55000
        ok_bad, bad_issues = verify_budget_math(bad)
        self.assertFalse(ok_bad)
        self.assertEqual(len(bad_issues), 1)


if __name__ == "__main__":
    unittest.main()
