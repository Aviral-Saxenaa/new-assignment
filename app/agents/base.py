"""Shared base helper for timed agent execution and SQLite audit logging."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.llm import LLMClient
from app.tools import ToolRegistry


@dataclass(slots=True)
class AgentResult:
    """Output wrapper returned by every agent for orchestrator persistence."""

    agent_name: str
    data: dict[str, Any]
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: int = 0
    notes: str = ""


class BaseAgent:
    name: str = "base_agent"

    def __init__(self, llm: LLMClient, tools: ToolRegistry) -> None:
        self.llm = llm
        self.tools = tools

    @staticmethod
    def _timer() -> float:
        return time.perf_counter()

    @staticmethod
    def _elapsed_ms(start: float) -> int:
        return int((time.perf_counter() - start) * 1000)
