"""SQLite persistence layer for sessions, agent runs, drafts, reviews, and artifacts."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import settings


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    client_name TEXT NOT NULL,
    industry TEXT NOT NULL DEFAULT 'retail',
    transcript_path TEXT,
    transcript_text TEXT NOT NULL,
    slack_channel_id TEXT,
    slack_thread_ts TEXT,
    status TEXT NOT NULL DEFAULT 'created',
    current_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    agent_name TEXT NOT NULL,
    status TEXT NOT NULL,
    input_summary TEXT NOT NULL DEFAULT '',
    output_json TEXT NOT NULL DEFAULT '{}',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    latency_ms INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS draft_versions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    proposal_json TEXT NOT NULL,
    markdown_summary TEXT NOT NULL,
    review_notes TEXT NOT NULL DEFAULT '',
    created_by_feedback TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(session_id, version),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS review_events (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    reviewer TEXT NOT NULL,
    source TEXT NOT NULL,
    action TEXT NOT NULL,
    feedback TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    slack_file_id TEXT,
    slack_permalink TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_session ON agent_runs(session_id, version);
CREATE INDEX IF NOT EXISTS idx_draft_versions_session ON draft_versions(session_id, version);
CREATE INDEX IF NOT EXISTS idx_review_events_session ON review_events(session_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_session ON artifacts(session_id, version);
CREATE INDEX IF NOT EXISTS idx_session_messages_session ON session_messages(session_id);
"""


class StateStore:
    """Thread-safe SQLite store backing cross-session proposal workflows."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else settings.sqlite_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ---- Sessions ----

    def create_session(
        self,
        *,
        title: str,
        client_name: str,
        transcript_text: str,
        industry: str = "retail",
        transcript_path: str | None = None,
        slack_channel_id: str | None = None,
        slack_thread_ts: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        sid = session_id or f"prop_{uuid.uuid4().hex[:12]}"
        now = utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    id, title, client_name, industry, transcript_path, transcript_text,
                    slack_channel_id, slack_thread_ts, status, current_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'created', 0, ?, ?)
                """,
                (
                    sid,
                    title,
                    client_name,
                    industry.lower(),
                    transcript_path,
                    transcript_text,
                    slack_channel_id,
                    slack_thread_ts,
                    now,
                    now,
                ),
            )
        return self.get_session(sid)  # type: ignore[return-value]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def get_session_by_thread(self, slack_channel_id: str, slack_thread_ts: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM sessions
                WHERE slack_channel_id = ? AND slack_thread_ts = ?
                ORDER BY updated_at DESC LIMIT 1
                """,
                (slack_channel_id, slack_thread_ts),
            ).fetchone()
        return dict(row) if row else None

    def list_sessions(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM sessions ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def update_session(
        self,
        session_id: str,
        *,
        status: str | None = None,
        current_version: int | None = None,
        slack_channel_id: str | None = None,
        slack_thread_ts: str | None = None,
    ) -> dict[str, Any] | None:
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [utc_now()]
        if status is not None:
            updates.append("status = ?")
            params.append(status)
        if current_version is not None:
            updates.append("current_version = ?")
            params.append(current_version)
        if slack_channel_id is not None:
            updates.append("slack_channel_id = ?")
            params.append(slack_channel_id)
        if slack_thread_ts is not None:
            updates.append("slack_thread_ts = ?")
            params.append(slack_thread_ts)
        params.append(session_id)

        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE sessions SET {', '.join(updates)} WHERE id = ?",
                params,
            )
        return self.get_session(session_id)

    # ---- Agent Runs ----

    def record_agent_run(
        self,
        *,
        session_id: str,
        version: int,
        agent_name: str,
        status: str,
        input_summary: str = "",
        output: dict[str, Any] | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        latency_ms: int = 0,
        error: str | None = None,
    ) -> dict[str, Any]:
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        now = utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (
                    id, session_id, version, agent_name, status, input_summary,
                    output_json, tool_calls_json, latency_ms, error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    session_id,
                    version,
                    agent_name,
                    status,
                    input_summary,
                    json.dumps(output or {}),
                    json.dumps(tool_calls or []),
                    latency_ms,
                    error,
                    now,
                ),
            )
        return {
            "id": run_id,
            "session_id": session_id,
            "version": version,
            "agent_name": agent_name,
            "status": status,
            "input_summary": input_summary,
            "output": output or {},
            "tool_calls": tool_calls or [],
            "latency_ms": latency_ms,
            "error": error,
            "created_at": now,
        }

    def list_agent_runs(self, session_id: str, version: int | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if version is not None:
                rows = conn.execute(
                    "SELECT * FROM agent_runs WHERE session_id = ? AND version = ? ORDER BY created_at ASC",
                    (session_id, version),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_runs WHERE session_id = ? ORDER BY created_at ASC",
                    (session_id,),
                ).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["output"] = json.loads(item.pop("output_json") or "{}")
            item["tool_calls"] = json.loads(item.pop("tool_calls_json") or "[]")
            results.append(item)
        return results

    # ---- Draft Versions ----

    def save_draft_version(
        self,
        *,
        session_id: str,
        version: int,
        proposal: dict[str, Any],
        markdown_summary: str,
        review_notes: str = "",
        created_by_feedback: str | None = None,
    ) -> dict[str, Any]:
        draft_id = f"draft_{uuid.uuid4().hex[:12]}"
        now = utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO draft_versions (
                    id, session_id, version, proposal_json, markdown_summary,
                    review_notes, created_by_feedback, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, version) DO UPDATE SET
                    proposal_json = excluded.proposal_json,
                    markdown_summary = excluded.markdown_summary,
                    review_notes = excluded.review_notes,
                    created_by_feedback = excluded.created_by_feedback,
                    created_at = excluded.created_at
                """,
                (
                    draft_id,
                    session_id,
                    version,
                    json.dumps(proposal),
                    markdown_summary,
                    review_notes,
                    created_by_feedback,
                    now,
                ),
            )
            conn.execute(
                "UPDATE sessions SET current_version = ?, updated_at = ? WHERE id = ?",
                (version, now, session_id),
            )
        return self.get_draft_version(session_id, version)  # type: ignore[return-value]

    def get_draft_version(self, session_id: str, version: int | None = None) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            if version is None:
                row = conn.execute(
                    "SELECT * FROM draft_versions WHERE session_id = ? ORDER BY version DESC LIMIT 1",
                    (session_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM draft_versions WHERE session_id = ? AND version = ?",
                    (session_id, version),
                ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["proposal"] = json.loads(item.pop("proposal_json") or "{}")
        return item

    def list_draft_versions(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM draft_versions WHERE session_id = ? ORDER BY version ASC",
                (session_id,),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["proposal"] = json.loads(item.pop("proposal_json") or "{}")
            results.append(item)
        return results

    # ---- Review Events (HITL) ----

    def record_review_event(
        self,
        *,
        session_id: str,
        version: int,
        reviewer: str,
        source: str,
        action: str,
        feedback: str = "",
    ) -> dict[str, Any]:
        if action not in {"approve", "request_changes"}:
            raise ValueError(f"Unsupported review action: {action}")
        event_id = f"rev_{uuid.uuid4().hex[:12]}"
        now = utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO review_events (
                    id, session_id, version, reviewer, source, action, feedback, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, session_id, version, reviewer, source, action, feedback, now),
            )
            new_status = "approved" if action == "approve" else "changes_requested"
            conn.execute(
                "UPDATE sessions SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, now, session_id),
            )
        return {
            "id": event_id,
            "session_id": session_id,
            "version": version,
            "reviewer": reviewer,
            "source": source,
            "action": action,
            "feedback": feedback,
            "created_at": now,
        }

    def list_review_events(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM review_events WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- Artifacts (DOCX + Slack delivery) ----

    def save_artifact(
        self,
        *,
        session_id: str,
        version: int,
        filename: str,
        file_path: str,
        file_size_bytes: int,
        sha256: str,
        slack_file_id: str | None = None,
        slack_permalink: str | None = None,
    ) -> dict[str, Any]:
        artifact_id = f"art_{uuid.uuid4().hex[:12]}"
        now = utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (
                    id, session_id, version, filename, file_path, file_size_bytes,
                    sha256, slack_file_id, slack_permalink, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_id,
                    session_id,
                    version,
                    filename,
                    file_path,
                    file_size_bytes,
                    sha256,
                    slack_file_id,
                    slack_permalink,
                    now,
                ),
            )
        return {
            "id": artifact_id,
            "session_id": session_id,
            "version": version,
            "filename": filename,
            "file_path": file_path,
            "file_size_bytes": file_size_bytes,
            "sha256": sha256,
            "slack_file_id": slack_file_id,
            "slack_permalink": slack_permalink,
            "created_at": now,
        }

    def update_artifact_slack_info(
        self,
        artifact_id: str,
        *,
        slack_file_id: str | None,
        slack_permalink: str | None,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE artifacts SET slack_file_id = ?, slack_permalink = ? WHERE id = ?",
                (slack_file_id, slack_permalink, artifact_id),
            )

    def list_artifacts(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE session_id = ? ORDER BY created_at DESC",
                (session_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_artifact(self, artifact_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM artifacts WHERE id = ?", (artifact_id,)).fetchone()
        return dict(row) if row else None

    # ---- Messages ----

    def append_message(
        self,
        *,
        session_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        now = utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO session_messages (id, session_id, role, content, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (msg_id, session_id, role, content, json.dumps(metadata or {}), now),
            )
        return {
            "id": msg_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "metadata": metadata or {},
            "created_at": now,
        }

    def list_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM session_messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            out.append(item)
        return out

    def get_session_bundle(self, session_id: str) -> dict[str, Any] | None:
        """Load complete persisted state for a session."""
        session = self.get_session(session_id)
        if not session:
            return None
        return {
            "session": session,
            "latest_draft": self.get_draft_version(session_id),
            "draft_versions": self.list_draft_versions(session_id),
            "agent_runs": self.list_agent_runs(session_id),
            "review_events": self.list_review_events(session_id),
            "artifacts": self.list_artifacts(session_id),
            "messages": self.list_messages(session_id),
        }
