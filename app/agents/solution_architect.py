"""Agent 2: Solution Architect — benchmarks past proposals via RAG metadata filters and designs phased options."""

from __future__ import annotations

import json

from app.agents.base import AgentResult, BaseAgent
from app.schemas import DiscoveryBrief, SolutionArchitecture


SYSTEM_PROMPT = """You are the Solution Architect Agent at empowrd.ai.
Your responsibility is to design a pragmatic, phased technical solution grounded in real past empowrd.ai proposals.

Always call:
1. get_budget_benchmarks(industry=...) to pull exact historical proposal cost ranges.
2. search_documents(source_type='proposal', industry=...) to find comparable engagements, architectures, and timelines.
3. search_documents(source_type='proposal', ...) across adjacent industries (e.g. logistics, distribution, fleet)
   for relevant integration patterns (QuickBooks, Shopify, legacy systems without full replacement).

Produce TWO clear options so leadership can resolve budget tensions transparently:
- option_a_core: Pragmatic Phase 1 scoped tightly around the client's lower stated budget (e.g., ~$50,000),
  building alongside their existing system rather than ripping it out.
- option_b_expanded: Full phased solution showing what additional approved budget (e.g., $85k-$110k) unlocks.

Ensure every budget option's total_cost_usd EXACTLY equals the sum of its line_items[*].cost_usd."""


class SolutionArchitectAgent(BaseAgent):
    name = "solution_architect"

    def run(
        self,
        *,
        brief: DiscoveryBrief,
        human_feedback: str | None = None,
    ) -> AgentResult:
        start = self._timer()
        research_prompt = (
            f"Design a phased solution for {brief.client_name} (industry: {brief.industry}).\n"
            f"Pain points: {json.dumps(brief.pain_points)}\n"
            f"Mandatory integrations: {json.dumps(brief.mandatory_integrations)}\n"
            f"Constraints: {json.dumps(brief.non_negotiable_constraints)}\n"
            f"Budget tensions: {json.dumps([t.model_dump() for t in brief.budget_tensions])}\n"
            "Use get_budget_benchmarks and search_documents(source_type='proposal', ...) with metadata filters "
            "before summarizing comparable engagements and integration patterns."
        )
        if human_feedback:
            research_prompt += f"\nIncorporate this human reviewer feedback:\n{human_feedback}\n"

        notes, trace = self.llm.run_with_tools(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=research_prompt,
            tools=self.tools.get_specs(["search_documents", "get_budget_benchmarks"]),
            tool_executor=self.tools.execute,
            max_tool_rounds=5,
        )

        synthesis_prompt = (
            "Produce a structured SolutionArchitecture JSON grounded in the RAG results below.\n"
            "CRITICAL: For both option_a_core and option_b_expanded, verify total_cost_usd == sum(line_items.cost_usd).\n\n"
            f"=== DISCOVERY BRIEF ===\n{brief.model_dump_json(indent=2)}\n\n"
            f"=== ARCHITECT RAG RESEARCH ===\n{notes}\n"
        )
        if human_feedback:
            synthesis_prompt += f"\n=== HUMAN FEEDBACK ===\n{human_feedback}\n"

        arch = self.llm.complete_json(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=synthesis_prompt,
            schema_model=SolutionArchitecture,
        )
        return AgentResult(
            agent_name=self.name,
            data=arch.model_dump(),
            tool_calls=trace,
            latency_ms=self._elapsed_ms(start),
            notes=notes[:600],
        )
