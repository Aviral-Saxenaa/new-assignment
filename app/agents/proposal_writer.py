"""Agent 3: Proposal Writer — synthesizes a client-ready proposal and incorporates human feedback."""

from __future__ import annotations

from datetime import datetime, timezone

from app.agents.base import AgentResult, BaseAgent
from app.schemas import DiscoveryBrief, ProposalDraft, SolutionArchitecture


SYSTEM_PROMPT = """You are the Senior Proposal Writer Agent at empowrd.ai.
Write crisp, commercial, client-ready proposals in the exact style and tone of empowrd.ai's past proposals
(clear executive summary, transparent handling of tensions/assumptions, concrete integrations, phased timeline,
explicit scope exclusions, and actionable next steps).

Rules:
- Respect every non-negotiable client constraint (e.g., preserve existing in-house systems and internal developer work).
- Address budget & timeline tensions diplomatically and directly so both executives feel heard.
- List both Option A (Core Phase) and Option B (Expanded Phase) with line-item budgets that sum exactly.
- Keep language jargon-free and usable for non-technical operations teams.
- If human feedback or reviewer revision notes are provided, explicitly address every single point."""


def render_markdown_summary(draft: ProposalDraft, version: int) -> str:
    """Format a concise Slack-friendly markdown summary for HITL review."""
    budget_lines = "\n".join(
        f"• *{opt.option_name}*: *${opt.total_cost_usd:,}* "
        f"(support: ${opt.ongoing_support_monthly_usd:,}/mo) — {opt.target_summary}"
        for opt in draft.budget_options
    )
    timeline_lines = "\n".join(
        f"• *{p.phase}* ({p.window}): {', '.join(p.deliverables[:3])}"
        for p in draft.timeline
    )
    return (
        f"*{draft.title}* — Draft *v{version}*\n"
        f"Client: *{draft.client_name}* | Prepared by: {draft.prepared_by} | Date: {draft.date_str}\n\n"
        f"*Executive Summary*\n{draft.executive_summary}\n\n"
        f"*Budget Options*\n{budget_lines}\n\n"
        f"*Timeline*\n{timeline_lines}\n\n"
        f"*Integrations*\n" + "\n".join(f"• {item}" for item in draft.integrations[:6])
    )


class ProposalWriterAgent(BaseAgent):
    name = "proposal_writer"

    def run(
        self,
        *,
        brief: DiscoveryBrief,
        architecture: SolutionArchitecture,
        version: int,
        previous_draft: ProposalDraft | None = None,
        human_feedback: str | None = None,
        reviewer_instructions: str | None = None,
    ) -> AgentResult:
        start = self._timer()
        today = datetime.now(timezone.utc).strftime("%B %d, %Y")

        prompt = (
            f"Draft Proposal version v{version} for {brief.client_name} (date: {today}).\n\n"
            f"=== DISCOVERY BRIEF ===\n{brief.model_dump_json(indent=2)}\n\n"
            f"=== SOLUTION ARCHITECTURE ===\n{architecture.model_dump_json(indent=2)}\n"
        )
        if previous_draft is not None:
            prompt += f"\n=== PREVIOUS DRAFT (v{version - 1}) ===\n{previous_draft.model_dump_json(indent=2)}\n"
        if human_feedback:
            prompt += f"\n=== HUMAN REVIEWER FEEDBACK (MUST ADDRESS) ===\n{human_feedback}\n"
        if reviewer_instructions:
            prompt += f"\n=== QA REVIEWER FIXES (MUST ADDRESS) ===\n{reviewer_instructions}\n"

        draft = self.llm.complete_json(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt,
            schema_model=ProposalDraft,
            temperature=0.25,
        )
        summary_md = render_markdown_summary(draft, version)

        return AgentResult(
            agent_name=self.name,
            data={"draft": draft.model_dump(), "markdown_summary": summary_md},
            tool_calls=[],
            latency_ms=self._elapsed_ms(start),
            notes=f"Drafted v{version} for {draft.client_name}",
        )
