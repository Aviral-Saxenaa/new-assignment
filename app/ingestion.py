"""Document loader, metadata extractor, and section-aware chunker for transcripts and proposals."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


INDUSTRY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "retail": ("retail", "shopify", "lightspeed", "store", "sku", "ecommerce", "pos"),
    "manufacturing": ("manufacturing", "production floor", "sensor", "machine", "fiix", "downtime"),
    "logistics": ("logistics", "supply chain", "hub", "sap business one"),
    "healthcare": ("medical", "clinic", "patient", "hipaa", "athenahealth", "baa"),
    "fleet": ("fleet", "delivery", "driver", "depot", "last-mile", "manifest"),
    "fintech": ("payment", "reconciliation", "ach", "soc 2", "transaction"),
    "distribution": ("distribution", "warehouse", "wms", "foodservice", "cold-storage"),
    "consulting": ("consulting", "harvest", "salesforce", "utilisation", "engagement"),
    "construction": ("construction", "field operations", "site", "subcontractor", "xero"),
}

PROPOSAL_FILENAME_INDUSTRIES: dict[str, str] = {
    "proposal_retail": "retail",
    "proposal_retail2": "retail",
    "proposal_manufacturing": "manufacturing",
    "proposal_logistics": "logistics",
    "proposal_healthcare": "healthcare",
    "proposal_fleet": "fleet",
    "proposal_fintech": "fintech",
    "proposal_distribution": "distribution",
    "proposal_consulting": "consulting",
    "proposal_construction": "construction",
}


@dataclass(slots=True)
class DocumentChunk:
    """Single chunk prepared for ChromaDB upsert with strictly scalar metadata."""

    chunk_id: str
    text: str
    metadata: dict[str, str | int | float | bool] = field(default_factory=dict)


def _deterministic_id(source_type: str, filename: str, section: str, idx: int, text: str) -> str:
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    safe_section = re.sub(r"[^a-z0-9]+", "_", section.lower()).strip("_") or "body"
    stem = Path(filename).stem
    return f"{source_type}__{stem}__{safe_section}__{idx:02d}__{digest}"


def _extract_year(date_str: str) -> int:
    match = re.search(r"\b(20\d{2})\b", date_str)
    return int(match.group(1)) if match else 0


def _extract_budget_usd(text: str) -> int:
    """Extract total project cost in USD from proposal or transcript headers."""
    patterns = (
        r"total(?:\s+project)?\s+cost:\s*\$([\d,]+)",
        r"set aside\s+(fifty|\$[\d,]+)",
    )
    for pat in patterns:
        match = re.search(pat, text, flags=re.IGNORECASE)
        if match:
            raw = match.group(1).lower()
            if raw == "fifty":
                return 50000
            return int(raw.replace("$", "").replace(",", ""))
    return 0


def _infer_industry(filename: str, text: str) -> str:
    stem = Path(filename).stem.lower()
    if stem in PROPOSAL_FILENAME_INDUSTRIES:
        return PROPOSAL_FILENAME_INDUSTRIES[stem]

    lower = text.lower()
    best_industry = "general"
    best_score = 0
    for industry, keywords in INDUSTRY_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in lower)
        if score > best_score:
            best_score = score
            best_industry = industry
    return best_industry


def _extract_header_value(text: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        match = re.search(rf"^{re.escape(label)}:\s*(.+)$", text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            return match.group(1).strip()
    return "Unknown"


def _normalize_section_name(raw_heading: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", raw_heading.lower()).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:48] or "section"


def _split_long_text(text: str, max_chars: int = 1200, overlap_chars: int = 180) -> list[str]:
    """Split oversized sections along paragraph or line boundaries with gentle overlap."""
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []

    units = [u.strip() for u in re.split(r"\n{2,}", text) if u.strip()]
    chunks: list[str] = []
    current = ""

    for unit in units:
        if not current:
            current = unit
        elif len(current) + len(unit) + 2 <= max_chars:
            current = f"{current}\n\n{unit}"
        else:
            chunks.append(current)
            tail = current[-overlap_chars:].strip()
            current = f"{tail}\n\n{unit}" if tail else unit

    if current:
        chunks.append(current)
    return chunks


def chunk_proposal(path: Path) -> list[DocumentChunk]:
    """Parse a past proposal text file into section-aware chunks with rich metadata."""
    text = path.read_text(encoding="utf-8")
    client_name = _extract_header_value(text, ("Prepared for", "Client"))
    date_str = _extract_header_value(text, ("Date",))
    year = _extract_year(date_str)
    budget_usd = _extract_budget_usd(text)
    industry = _infer_industry(path.name, text)
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), path.stem)

    blocks = [b.strip() for b in re.split(r"\n\s*---\s*\n", text) if b.strip()]
    chunks: list[DocumentChunk] = []
    chunk_idx = 0

    for block in blocks:
        lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue

        heading = lines[0].strip()
        is_section_heading = bool(re.match(r"^[A-Z0-9][A-Z0-9\s,&/-]{2,}$", heading))
        section_name = _normalize_section_name(heading) if is_section_heading else "header_overview"

        for sub_text in _split_long_text(block):
            enriched_text = (
                f"[Proposal: {first_line} | Client: {client_name} | Industry: {industry} "
                f"| Budget: ${budget_usd:,} | Date: {date_str} | Section: {section_name}]\n\n{sub_text}"
            )
            metadata: dict[str, str | int | float | bool] = {
                "source_type": "proposal",
                "filename": path.name,
                "doc_title": first_line,
                "client_name": client_name,
                "industry": industry,
                "section": section_name,
                "date": date_str,
                "year": year,
                "budget_usd": budget_usd,
                "chunk_index": chunk_idx,
            }
            chunks.append(
                DocumentChunk(
                    chunk_id=_deterministic_id("proposal", path.name, section_name, chunk_idx, sub_text),
                    text=enriched_text,
                    metadata=metadata,
                )
            )
            chunk_idx += 1

    return chunks


def chunk_transcript(path: Path) -> list[DocumentChunk]:
    """Parse a client discovery transcript into speaker-aware overlapping chunks."""
    text = path.read_text(encoding="utf-8")
    client_name = _extract_header_value(text, ("Company", "Client"))
    date_str = _extract_header_value(text, ("Date",))
    participants = _extract_header_value(text, ("Participants",))
    year = _extract_year(date_str)
    budget_usd = _extract_budget_usd(text)
    industry = _infer_industry(path.name, text)

    parts = [p.strip() for p in re.split(r"\n\s*---\s*\n", text) if p.strip()]
    body = max(parts, key=len) if parts else text
    body = re.sub(r"\nEND OF TRANSCRIPT\s*$", "", body, flags=re.IGNORECASE).strip()

    chunks: list[DocumentChunk] = []
    for idx, sub_text in enumerate(_split_long_text(body, max_chars=1100, overlap_chars=220)):
        enriched_text = (
            f"[Client Discovery Transcript | Client: {client_name} | Industry: {industry} "
            f"| Date: {date_str} | Participants: {participants}]\n\n{sub_text}"
        )
        metadata: dict[str, str | int | float | bool] = {
            "source_type": "transcript",
            "filename": path.name,
            "doc_title": f"Discovery Call - {client_name}",
            "client_name": client_name,
            "industry": industry,
            "section": "discovery_dialogue",
            "date": date_str,
            "year": year,
            "budget_usd": budget_usd,
            "chunk_index": idx,
        }
        chunks.append(
            DocumentChunk(
                chunk_id=_deterministic_id("transcript", path.name, "discovery_dialogue", idx, sub_text),
                text=enriched_text,
                metadata=metadata,
            )
        )
    return chunks


def load_all_documents(data_dir: Path | str) -> list[DocumentChunk]:
    """Load both required RAG sources (transcripts + past proposals) from data_dir."""
    base = Path(data_dir)
    all_chunks: list[DocumentChunk] = []

    transcripts_dir = base / "transcripts"
    if transcripts_dir.exists():
        for path in sorted(transcripts_dir.glob("*.txt")):
            all_chunks.extend(chunk_transcript(path))

    proposals_dir = base / "proposals"
    if proposals_dir.exists():
        for path in sorted(proposals_dir.glob("*.txt")):
            all_chunks.extend(chunk_proposal(path))

    return all_chunks


def extract_budget_benchmarks(
    chunks: list[DocumentChunk],
    industry: str | None = None,
) -> dict[str, Any]:
    """Compute deduplicated proposal budget statistics from document metadata."""
    seen_clients: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        meta = chunk.metadata
        if meta.get("source_type") != "proposal":
            continue
        if industry and str(meta.get("industry", "")).lower() != industry.lower():
            continue
        budget = int(meta.get("budget_usd", 0) or 0)
        client = str(meta.get("client_name", "Unknown"))
        if budget > 0 and client not in seen_clients:
            seen_clients[client] = {
                "client_name": client,
                "industry": meta.get("industry"),
                "date": meta.get("date"),
                "budget_usd": budget,
                "filename": meta.get("filename"),
            }

    items = sorted(seen_clients.values(), key=lambda x: x["budget_usd"])
    budgets = [i["budget_usd"] for i in items]
    return {
        "industry_filter": industry or "all",
        "count": len(items),
        "min_budget_usd": min(budgets) if budgets else 0,
        "max_budget_usd": max(budgets) if budgets else 0,
        "avg_budget_usd": round(sum(budgets) / len(budgets)) if budgets else 0,
        "proposals": items,
    }
