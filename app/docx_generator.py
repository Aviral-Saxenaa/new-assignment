"""Generate polished executive-ready .docx proposals using python-docx."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings
from app.db import StateStore
from app.schemas import BudgetOption, ProposalDraft


# Color palette (empowrd.ai slate & deep teal)
NAVY_HEX = "1E293B"
TEAL_HEX = "0F766E"
SLATE_HEX = "475569"
LIGHT_BG_HEX = "F1F5F9"
BORDER_HEX = "CBD5E1"


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "proposal"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _set_cell_shading(cell: Any, fill_hex: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


def _set_paragraph_bottom_border(paragraph: Any, color_hex: str = TEAL_HEX, size: str = "12") -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), size)
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color_hex)
    p_bdr.append(bottom)
    p_pr.append(p_bdr)


def _add_section_heading(doc: Any, text: str) -> Any:
    from docx.shared import Pt, RGBColor

    para = doc.add_paragraph()
    para.paragraph_format.space_before = Pt(14)
    para.paragraph_format.space_after = Pt(6)
    para.paragraph_format.keep_with_next = True
    run = para.add_run(text.upper())
    run.bold = True
    run.font.size = Pt(11.5)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor.from_string(NAVY_HEX)
    _set_paragraph_bottom_border(para, TEAL_HEX, "8")
    return para


def _add_bullets(doc: Any, items: list[str]) -> None:
    from docx.shared import Pt, RGBColor

    for item in items:
        para = doc.add_paragraph(style="List Bullet")
        para.paragraph_format.space_after = Pt(3)
        run = para.add_run(item)
        run.font.size = Pt(10)
        run.font.name = "Calibri"
        run.font.color.rgb = RGBColor.from_string("1F2937")


def _add_budget_option_table(doc: Any, opt: BudgetOption) -> None:
    from docx.shared import Pt, RGBColor

    sub = doc.add_paragraph()
    sub.paragraph_format.space_before = Pt(8)
    sub.paragraph_format.space_after = Pt(2)
    title_run = sub.add_run(f"{opt.option_name} — ${opt.total_cost_usd:,}")
    title_run.bold = True
    title_run.font.size = Pt(11)
    title_run.font.name = "Calibri"
    title_run.font.color.rgb = RGBColor.from_string(TEAL_HEX)

    desc = doc.add_paragraph(opt.target_summary)
    desc.paragraph_format.space_after = Pt(4)
    for r in desc.runs:
        r.font.size = Pt(9.5)
        r.font.italic = True
        r.font.color.rgb = RGBColor.from_string(SLATE_HEX)

    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    headers = ["Line Item", "Investment (USD)", "Notes"]
    hdr_cells = table.rows[0].cells
    for idx, label in enumerate(headers):
        _set_cell_shading(hdr_cells[idx], NAVY_HEX)
        run = hdr_cells[idx].paragraphs[0].add_run(label)
        run.bold = True
        run.font.size = Pt(9.5)
        run.font.color.rgb = RGBColor.from_string("FFFFFF")

    for row_idx, item in enumerate(opt.line_items):
        cells = table.add_row().cells
        if row_idx % 2 == 1:
            for c in cells:
                _set_cell_shading(c, LIGHT_BG_HEX)
        cells[0].text = item.item
        cells[1].text = f"${item.cost_usd:,}"
        cells[2].text = item.notes or ""
        for c in cells:
            for r in c.paragraphs[0].runs:
                r.font.size = Pt(9.5)
                r.font.name = "Calibri"

    total_cells = table.add_row().cells
    for c in total_cells:
        _set_cell_shading(c, "E2E8F0")
    total_cells[0].paragraphs[0].add_run("Total Project Investment").bold = True
    total_cells[1].paragraphs[0].add_run(f"${opt.total_cost_usd:,}").bold = True
    support_note = (
        f"Ongoing support: ${opt.ongoing_support_monthly_usd:,}/month"
        if opt.ongoing_support_monthly_usd > 0
        else "Optional post-launch support"
    )
    total_cells[2].paragraphs[0].add_run(support_note)
    for c in total_cells:
        for r in c.paragraphs[0].runs:
            r.font.size = Pt(9.5)
            r.font.name = "Calibri"

    if opt.what_is_included:
        inc = doc.add_paragraph()
        inc.paragraph_format.space_before = Pt(4)
        inc.add_run("Included: ").bold = True
        inc.add_run("; ".join(opt.what_is_included))
        for r in inc.runs:
            r.font.size = Pt(9.5)

    if opt.tradeoffs:
        tr = doc.add_paragraph()
        tr.paragraph_format.space_after = Pt(6)
        tr.add_run("Key trade-off: ").bold = True
        tr.add_run(opt.tradeoffs)
        for r in tr.runs:
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor.from_string(SLATE_HEX)


def build_proposal_docx(
    draft: ProposalDraft,
    *,
    version: int,
    output_path: Path,
) -> Path:
    """Render a ProposalDraft model to a formatted .docx file."""
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()

    # Page margins
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.75)
        section.left_margin = Inches(0.85)
        section.right_margin = Inches(0.85)
        section.different_first_page_header_footer = True

        hdr_p = section.header.paragraphs[0]
        hdr_run = hdr_p.add_run(f"{draft.prepared_by}  |  {draft.client_name} Proposal  |  Confidential")
        hdr_run.font.size = Pt(8.5)
        hdr_run.font.color.rgb = RGBColor.from_string(SLATE_HEX)

        ftr_p = section.footer.paragraphs[0]
        ftr_run = ftr_p.add_run(f"{draft.title}  —  Version v{version}  ({draft.date_str})")
        ftr_run.font.size = Pt(8.5)
        ftr_run.font.color.rgb = RGBColor.from_string(SLATE_HEX)

    # Cover Page
    kicker = doc.add_paragraph()
    kicker.paragraph_format.space_before = Pt(96)
    kicker_run = kicker.add_run("PROPOSAL  |  CONFIDENTIAL")
    kicker_run.bold = True
    kicker_run.font.size = Pt(11)
    kicker_run.font.color.rgb = RGBColor.from_string(TEAL_HEX)

    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(12)
    title_p.paragraph_format.space_after = Pt(14)
    title_run = title_p.add_run(draft.title)
    title_run.bold = True
    title_run.font.size = Pt(26)
    title_run.font.name = "Calibri"
    title_run.font.color.rgb = RGBColor.from_string(NAVY_HEX)
    _set_paragraph_bottom_border(title_p, TEAL_HEX, "18")

    meta_lines = [
        ("Prepared for", draft.client_name),
        ("Prepared by", draft.prepared_by),
        ("Date", draft.date_str),
        ("Draft Version", f"v{version} (Approved)"),
    ]
    for label, val in meta_lines:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(4)
        lr = p.add_run(f"{label}: ")
        lr.bold = True
        lr.font.size = Pt(11)
        lr.font.color.rgb = RGBColor.from_string(SLATE_HEX)
        vr = p.add_run(val)
        vr.font.size = Pt(11)
        vr.font.color.rgb = RGBColor.from_string(NAVY_HEX)

    doc.add_page_break()

    # Body sections
    _add_section_heading(doc, "Executive Summary")
    exec_p = doc.add_paragraph(draft.executive_summary)
    exec_p.paragraph_format.space_after = Pt(6)
    for r in exec_p.runs:
        r.font.size = Pt(10)
        r.font.name = "Calibri"

    if draft.understanding_and_tensions:
        _add_section_heading(doc, "Understanding Your Context & Key Tensions")
        _add_bullets(doc, draft.understanding_and_tensions)

    if draft.proposed_solution:
        _add_section_heading(doc, "Proposed Solution")
        _add_bullets(doc, draft.proposed_solution)

    if draft.technical_approach:
        _add_section_heading(doc, "Technical Approach")
        _add_bullets(doc, draft.technical_approach)

    if draft.integrations:
        _add_section_heading(doc, "System Integrations")
        _add_bullets(doc, draft.integrations)

    if draft.timeline:
        _add_section_heading(doc, "Phased Timeline")
        t_table = doc.add_table(rows=1, cols=3)
        t_table.style = "Table Grid"
        for idx, label in enumerate(["Phase", "Window", "Key Deliverables"]):
            cell = t_table.rows[0].cells[idx]
            _set_cell_shading(cell, NAVY_HEX)
            run = cell.paragraphs[0].add_run(label)
            run.bold = True
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor.from_string("FFFFFF")
        for r_idx, phase in enumerate(draft.timeline):
            cells = t_table.add_row().cells
            if r_idx % 2 == 1:
                for c in cells:
                    _set_cell_shading(c, LIGHT_BG_HEX)
            cells[0].text = phase.phase
            cells[1].text = phase.window
            cells[2].text = "; ".join(phase.deliverables)
            for c in cells:
                for r in c.paragraphs[0].runs:
                    r.font.size = Pt(9.5)
                    r.font.name = "Calibri"

    if draft.budget_options:
        _add_section_heading(doc, "Investment Options")
        for opt in draft.budget_options:
            _add_budget_option_table(doc, opt)

    if draft.assumptions_and_constraints:
        _add_section_heading(doc, "Assumptions & Constraints")
        _add_bullets(doc, draft.assumptions_and_constraints)

    if draft.out_of_scope:
        _add_section_heading(doc, "Out of Scope")
        _add_bullets(doc, draft.out_of_scope)

    if draft.next_steps:
        _add_section_heading(doc, "Next Steps")
        for idx, step in enumerate(draft.next_steps, start=1):
            p = doc.add_paragraph(f"{idx}. {step}")
            p.paragraph_format.space_after = Pt(3)
            for r in p.runs:
                r.font.size = Pt(10)
                r.font.name = "Calibri"

    if draft.references_used:
        _add_section_heading(doc, "Comparable Engagement References")
        _add_bullets(doc, draft.references_used)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


def generate_and_record_docx(
    *,
    store: StateStore,
    session_id: str,
    version: int | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Load persisted draft from SQLite, build .docx file, and record artifact metadata."""
    draft_row = store.get_draft_version(session_id, version=version)
    if not draft_row:
        raise ValueError(f"No draft found for session={session_id} version={version}")

    actual_version = int(draft_row["version"])
    draft = ProposalDraft.model_validate(draft_row["proposal"])

    store.update_session(session_id, status="generating_docx")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"{_slugify(draft.client_name)}_proposal_v{actual_version}_{ts}.docx"
    target_dir = output_dir or settings.generated_docs_dir
    out_path = target_dir / filename

    build_proposal_docx(draft, version=actual_version, output_path=out_path)
    artifact = store.save_artifact(
        session_id=session_id,
        version=actual_version,
        filename=filename,
        file_path=str(out_path),
        file_size_bytes=out_path.stat().st_size,
        sha256=_sha256_file(out_path),
    )
    return artifact
