"""Pydantic v2 schemas shared across agents, orchestrator, DOCX generator, and FastAPI."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Stakeholder(BaseModel):
    name: str
    role: str
    priorities: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)


class TensionItem(BaseModel):
    topic: str
    position_a: str
    position_b: str
    recommended_handling: str


class DiscoveryBrief(BaseModel):
    client_name: str
    industry: str = "retail"
    company_summary: str
    locations_and_scale: str = ""
    stakeholders: list[Stakeholder] = Field(default_factory=list)
    pain_points: list[str] = Field(default_factory=list)
    budget_tensions: list[TensionItem] = Field(default_factory=list)
    timeline_tensions: list[TensionItem] = Field(default_factory=list)
    mandatory_integrations: list[str] = Field(default_factory=list)
    future_integrations: list[str] = Field(default_factory=list)
    non_negotiable_constraints: list[str] = Field(default_factory=list)
    success_criteria: list[str] = Field(default_factory=list)
    evidence_quotes: list[str] = Field(default_factory=list)


class ComparableProposal(BaseModel):
    client_name: str
    industry: str
    budget_usd: int
    filename: str
    relevance_note: str


class BudgetLineItem(BaseModel):
    item: str
    cost_usd: int
    notes: str = ""


class BudgetOption(BaseModel):
    option_name: str
    target_summary: str
    total_cost_usd: int
    ongoing_support_monthly_usd: int = 0
    line_items: list[BudgetLineItem] = Field(default_factory=list)
    what_is_included: list[str] = Field(default_factory=list)
    tradeoffs: str = ""


class TimelinePhase(BaseModel):
    phase: str
    window: str
    deliverables: list[str] = Field(default_factory=list)


class SolutionArchitecture(BaseModel):
    architecture_summary: str
    reuse_strategy: str
    comparable_proposals: list[ComparableProposal] = Field(default_factory=list)
    benchmark_summary: str = ""
    integration_plan: list[str] = Field(default_factory=list)
    option_a_core: BudgetOption
    option_b_expanded: BudgetOption
    phased_timeline: list[TimelinePhase] = Field(default_factory=list)
    technical_risks: list[str] = Field(default_factory=list)


class ProposalDraft(BaseModel):
    title: str
    client_name: str
    prepared_by: str = "empowrd.ai"
    date_str: str
    executive_summary: str
    understanding_and_tensions: list[str] = Field(default_factory=list)
    proposed_solution: list[str] = Field(default_factory=list)
    technical_approach: list[str] = Field(default_factory=list)
    integrations: list[str] = Field(default_factory=list)
    timeline: list[TimelinePhase] = Field(default_factory=list)
    budget_options: list[BudgetOption] = Field(default_factory=list)
    assumptions_and_constraints: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    references_used: list[str] = Field(default_factory=list)


class QualityReview(BaseModel):
    passed: bool
    score: int = Field(ge=0, le=100)
    budget_math_ok: bool
    checklist: list[str] = Field(default_factory=list)
    constraint_gaps: list[str] = Field(default_factory=list)
    revision_instructions: str = ""
    summary_for_human: str = ""
