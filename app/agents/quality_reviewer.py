"""Agent 4: Quality Reviewer — deterministic budget math verification + constraint/risk QA audit."""

from __future__ import annotations

from app.agents.base import AgentResult, BaseAgent
from app.schemas import DiscoveryBrief, ProposalDraft, QualityReview


SYSTEM_PROMPT = """You are the Quality Reviewer Agent at empowrd.ai.
Audit the drafted proposal rigorously before it goes to a human consultant for sign-off.

Check:
1. Every pain point, stakeholder concern, and non-negotiable constraint from the DiscoveryBrief is honored.
2. Budget tensions and timeline tensions are clearly addressed (no silent assumptions).
3. Mandatory integrations are explicitly covered; future/unconfirmed tools are scoped carefully.
4. No "rip and replace" language if the client asked to preserve existing internal work.
5. Tone is clear, commercially grounded, and honest about trade-offs.
6. Flag any human feedback items that were missed on revision rounds.

Set passed=true only if score >= 80 AND budget_math_ok is true AND there are no critical constraint gaps."""


def verify_budget_math(draft: ProposalDraft) -> tuple[bool, list[str]]:
    """Deterministically verify line-item sums match stated option totals."""
    issues: list[str] = []
    if not draft.budget_options:
        return False, ["Proposal must include at least one budget option."]

    for opt in draft.budget_options:
        if not opt.line_items:
            issues.append(f"{opt.option_name}: missing line_items breakdown.")
            continue
        computed = sum(item.cost_usd for item in opt.line_items)
        if computed != opt.total_cost_usd:
            issues.append(
                f"{opt.option_name}: stated total ${opt.total_cost_usd:,} != line-item sum ${computed:,}."
            )
    return (len(issues) == 0), issues


class QualityReviewerAgent(BaseAgent):
    name = "quality_reviewer"

    def run(
        self,
        *,
        brief: DiscoveryBrief,
        draft: ProposalDraft,
        human_feedback: str | None = None,
    ) -> AgentResult:
        start = self._timer()
        math_ok, math_issues = verify_budget_math(draft)

        prompt = (
            "Audit the proposal draft against the discovery brief and deterministic budget check.\n\n"
            f"=== BUDGET MATH CHECK ===\npassed={math_ok}, issues={math_issues}\n\n"
            f"=== DISCOVERY BRIEF ===\n{brief.model_dump_json(indent=2)}\n\n"
            f"=== PROPOSAL DRAFT ===\n{draft.model_dump_json(indent=2)}\n"
        )
        if human_feedback:
            prompt += f"\n=== HUMAN FEEDBACK TO VERIFY ===\n{human_feedback}\n"

        review = self.llm.complete_json(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt,
            schema_model=QualityReview,
            temperature=0.1,
        )

        # Enforce deterministic math result strictly regardless of LLM judgment
        if not math_ok:
            review.budget_math_ok = False
            review.passed = False
            review.constraint_gaps = list(dict.fromkeys([*review.constraint_gaps, *math_issues]))
            extra = " Fix budget arithmetic: " + "; ".join(math_issues)
            review.revision_instructions = (review.revision_instructions + extra).strip()

        return AgentResult(
            agent_name=self.name,
            data=review.model_dump(),
            tool_calls=[],
            latency_ms=self._elapsed_ms(start),
            notes=f"score={review.score}, passed={review.passed}, budget_math_ok={review.budget_math_ok}",
        )
