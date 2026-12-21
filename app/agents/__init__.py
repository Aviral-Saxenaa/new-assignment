"""Specialized agents for the multi-agent proposal generation workflow."""

from app.agents.discovery_analyst import DiscoveryAnalystAgent
from app.agents.solution_architect import SolutionArchitectAgent
from app.agents.proposal_writer import ProposalWriterAgent
from app.agents.quality_reviewer import QualityReviewerAgent

__all__ = [
    "DiscoveryAnalystAgent",
    "SolutionArchitectAgent",
    "ProposalWriterAgent",
    "QualityReviewerAgent",
]
