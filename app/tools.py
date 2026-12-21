"""Tool-calling registry exposing RAG search, benchmarking, persistence, DOCX, and Slack tools."""

from __future__ import annotations

import json
from typing import Any, Callable

from app.db import StateStore
from app.rag import ChromaVectorStore


DocxCallback = Callable[[str, int], dict[str, Any]]
SlackFileCallback = Callable[[str, str, str], dict[str, Any]]


def _tool_spec(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


class ToolRegistry:
    """Central registry of OpenAI/Groq-compatible tools used by the multi-agent system."""

    def __init__(
        self,
        *,
        store: StateStore,
        vector_store: ChromaVectorStore,
        on_generate_docx: DocxCallback | None = None,
        on_send_slack_file: SlackFileCallback | None = None,
    ) -> None:
        self.store = store
        self.vector_store = vector_store
        self.on_generate_docx = on_generate_docx
        self.on_send_slack_file = on_send_slack_file

        self._specs: dict[str, dict[str, Any]] = {
            "search_documents": _tool_spec(
                name="search_documents",
                description=(
                    "Semantic vector search over ChromaDB with optional metadata filters. "
                    "Use source_type='transcript' for the discovery call or 'proposal' for past empowrd.ai proposals."
                ),
                properties={
                    "query": {"type": "string", "description": "Natural language search query"},
                    "source_type": {
                        "type": "string",
                        "enum": ["transcript", "proposal"],
                        "description": "Filter by document source type",
                    },
                    "industry": {
                        "type": "string",
                        "description": "Optional industry filter (retail, logistics, manufacturing, healthcare, fleet, fintech, distribution, consulting, construction)",
                    },
                    "section": {
                        "type": "string",
                        "description": "Optional normalized section name (e.g. budget, timeline, executive_summary, integrations)",
                    },
                    "max_budget_usd": {
                        "type": "integer",
                        "description": "Only return chunks whose proposal budget_usd is <= this amount",
                    },
                    "n_results": {
                        "type": "integer",
                        "description": "Number of top chunks to retrieve (1-8)",
                        "default": 5,
                    },
                },
                required=["query"],
            ),
            "get_budget_benchmarks": _tool_spec(
                name="get_budget_benchmarks",
                description="Return min, max, average, and itemized total budgets from past proposals (optionally filtered by industry).",
                properties={
                    "industry": {
                        "type": "string",
                        "description": "Optional industry filter such as 'retail' or 'logistics'",
                    },
                },
            ),
            "get_session_history": _tool_spec(
                name="get_session_history",
                description="Load prior draft versions and human reviewer feedback persisted in SQLite for a session.",
                properties={
                    "session_id": {"type": "string", "description": "Proposal session ID"},
                },
                required=["session_id"],
            ),
            "save_draft_version": _tool_spec(
                name="save_draft_version",
                description="Persist a versioned proposal draft snapshot into SQLite.",
                properties={
                    "session_id": {"type": "string"},
                    "version": {"type": "integer"},
                    "proposal_json": {"type": "object"},
                    "markdown_summary": {"type": "string"},
                    "review_notes": {"type": "string"},
                },
                required=["session_id", "version", "proposal_json", "markdown_summary"],
            ),
            "generate_proposal_docx": _tool_spec(
                name="generate_proposal_docx",
                description="Generate a formatted .docx proposal file using python-docx for an approved draft version.",
                properties={
                    "session_id": {"type": "string"},
                    "version": {"type": "integer"},
                },
                required=["session_id", "version"],
            ),
            "send_slack_file": _tool_spec(
                name="send_slack_file",
                description="Upload a generated .docx artifact to the session's Slack thread using files_upload_v2.",
                properties={
                    "session_id": {"type": "string"},
                    "artifact_id": {"type": "string"},
                    "comment": {"type": "string"},
                },
                required=["session_id", "artifact_id"],
            ),
        }

    def get_specs(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        if names is None:
            return list(self._specs.values())
        return [self._specs[n] for n in names if n in self._specs]

    def execute(self, name: str, args: dict[str, Any]) -> str:
        """Execute a registered tool and return a JSON string for the LLM."""
        try:
            result = self._dispatch(name, args)
            return json.dumps(result, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": f"{name} failed: {exc}"})

    def _dispatch(self, name: str, args: dict[str, Any]) -> Any:
        if name == "search_documents":
            n_results = max(1, min(8, int(args.get("n_results", 5))))
            hits = self.vector_store.search(
                query=str(args.get("query", "")),
                n_results=n_results,
                source_type=args.get("source_type") or None,
                industry=args.get("industry") or None,
                section=args.get("section") or None,
                max_budget_usd=int(args["max_budget_usd"]) if args.get("max_budget_usd") is not None else None,
            )
            return {"count": len(hits), "hits": hits}

        if name == "get_budget_benchmarks":
            return self.vector_store.get_budget_benchmarks(industry=args.get("industry") or None)

        if name == "get_session_history":
            sid = str(args["session_id"])
            return {
                "drafts": [
                    {"version": d["version"], "review_notes": d["review_notes"], "created_by_feedback": d["created_by_feedback"]}
                    for d in self.store.list_draft_versions(sid)
                ],
                "reviews": self.store.list_review_events(sid),
            }

        if name == "save_draft_version":
            saved = self.store.save_draft_version(
                session_id=str(args["session_id"]),
                version=int(args["version"]),
                proposal=dict(args["proposal_json"]),
                markdown_summary=str(args["markdown_summary"]),
                review_notes=str(args.get("review_notes", "")),
            )
            return {"saved": True, "version": saved["version"], "id": saved["id"]}

        if name == "generate_proposal_docx":
            if self.on_generate_docx is None:
                raise RuntimeError("DOCX generator hook is not configured yet.")
            return self.on_generate_docx(str(args["session_id"]), int(args["version"]))

        if name == "send_slack_file":
            if self.on_send_slack_file is None:
                raise RuntimeError("Slack file delivery hook is not configured yet.")
            return self.on_send_slack_file(
                str(args["session_id"]),
                str(args["artifact_id"]),
                str(args.get("comment", "Approved proposal attached.")),
            )

        raise ValueError(f"Unknown tool: {name}")
