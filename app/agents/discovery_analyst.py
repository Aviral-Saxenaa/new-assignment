"""Agent 1: Discovery Analyst — extracts client pain points, tensions, and constraints from transcripts."""

from __future__ import annotations

from app.agents.base import AgentResult, BaseAgent
from app.schemas import DiscoveryBrief


SYSTEM_PROMPT = """You are the Discovery Analyst Agent at empowrd.ai.
Your responsibility is to carefully analyze the client discovery transcript (and retrieve corroborating
chunks via search_documents with source_type='transcript').

Pay close attention to:
1. Stakeholder disagreements and hidden tensions (e.g., CEO vs Ops Manager on budget range or timeline).
2. Non-negotiable constraints (especially existing systems or internal staff work that must NOT be ripped out).
3. Mandatory integrations vs future nice-to-haves.
4. Operational pain points with concrete metrics/examples from the transcript.
5. Exact quotes that justify your findings.

Never invent facts that are not supported by the transcript."""


class DiscoveryAnalystAgent(BaseAgent):
    name = "discovery_analyst"

    def run(
        self,
        *,
        client_name: str,
        industry: str,
        transcript_text: str,
        human_feedback: str | None = None,
    ) -> AgentResult:
        start = self._timer()
        research_prompt = (
            f"Client: {client_name} (industry: {industry})\n"
            "First call search_documents with source_type='transcript' to verify budget signals, "
            "timeline expectations, integrations, and existing-system constraints. Then summarize your findings.\n"
        )
        if human_feedback:
            research_prompt += f"\nHuman reviewer feedback to focus on:\n{human_feedback}\n"

        notes, trace = self.llm.run_with_tools(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=research_prompt,
            tools=self.tools.get_specs(["search_documents"]),
            tool_executor=self.tools.execute,
            max_tool_rounds=4,
        )

        synthesis_prompt = (
            f"Synthesize a structured DiscoveryBrief for {client_name}.\n\n"
            f"=== FULL TRANSCRIPT ===\n{transcript_text}\n\n"
            f"=== RAG RETRIEVAL NOTES ===\n{notes}\n"
        )
        if human_feedback:
            synthesis_prompt += f"\n=== HUMAN FEEDBACK ===\n{human_feedback}\n"

        brief = self.llm.complete_json(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=synthesis_prompt,
            schema_model=DiscoveryBrief,
        )
        return AgentResult(
            agent_name=self.name,
            data=brief.model_dump(),
            tool_calls=trace,
            latency_ms=self._elapsed_ms(start),
            notes=notes[:600],
        )
