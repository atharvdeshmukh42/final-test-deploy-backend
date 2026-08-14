"""Store PDF reports: whole-project material requirement, the dispatch log,
consumables sent, and a site stock estimate. The Store-domain counterpart to
project_reports.py's door/frame production reports, built on the same
_base.py primitives.
"""

from reportlab.lib.units import mm
from reportlab.platypus import Paragraph

from app.domain.enums import StoreItemKind
from app.models import Project
from app.reports._base import CELL, SUB, doc, eyebrow, grid, heading, metric_band, project_subtitle
from app.schemas.store import MaterialRequirementSummary, StoreSummary


def _subtitle(project: Project, note: str | None = None) -> str:
    return project_subtitle(project.name or f"Project #{project.id}", note)


def _title(project: Project, report: str) -> str:
    return f"{project.name or f'Project #{project.id}'} — {report}"


def _empty(document, buffer, story: list, message: str) -> bytes:
    story.append(Paragraph(message, SUB))
    document.build(story)
    return buffer.getvalue()


def material_requirement_report(project: Project, requirement: MaterialRequirementSummary) -> bytes:
    """What the whole project will need once every door/frame is done,
    versus what's been sent — the "what's still left to send from HQ" view."""
    document, buffer = doc(_title(project, "material requirement"), wide=False)
    story = heading("Material requirement", _subtitle(project))
    story.append(metric_band([
        ("Required", str(requirement.total_required)),
        ("Dispatched", str(requirement.total_dispatched)),
        ("Pending", str(requirement.total_pending)),
    ]))
    if not requirement.rows:
        return _empty(
            document, buffer, story,
            "No material has a defined requirement yet — add per-door/frame usage in Utilization.",
        )

    rows = [["Item", "Brand", "Required", "Dispatched", "Pending"]]
    for r in requirement.rows:
        rows.append([
            r.item_name, r.brand or "—",
            str(r.required_qty), str(r.dispatched_qty), str(r.pending_qty),
        ])
    story += [
        eyebrow("BY MATERIAL"),
        grid(rows, [60 * mm, 34 * mm, 26 * mm, 26 * mm, 26 * mm], right={2, 3, 4}),
    ]
    document.build(story)
    return buffer.getvalue()


def dispatch_log_report(project: Project, summary: StoreSummary) -> bytes:
    """Chronological record of every dispatch and what came back — the
    paperwork-reconciliation report."""
    document, buffer = doc(_title(project, "dispatch log"), wide=True)
    story = heading("Dispatch log", _subtitle(project))
    story.append(metric_band([
        ("Dispatches", str(len(summary.dispatches))),
        ("Total sent", str(summary.total_dispatched)),
    ]))
    if not summary.dispatches:
        return _empty(document, buffer, story, "Nothing has been dispatched to this project yet.")

    rows = [["Date", "Item", "Qty sent", "Returned", "Sent by", "Note"]]
    for d in summary.dispatches:
        for line in d.lines:
            rows.append([
                f"{d.created_at:%d %b %Y}",
                line.item_name,
                str(line.quantity),
                str(line.returned_quantity) if line.returned_quantity else "—",
                d.dispatched_by or "—",
                Paragraph(d.note or "—", CELL),
            ])
    widths = [22, 46, 20, 20, 32, 60]
    story += [eyebrow("DISPATCHES"), grid(rows, [w * mm for w in widths], right={2, 3})]
    document.build(story)
    return buffer.getvalue()


def consumables_report(project: Project, summary: StoreSummary) -> bytes:
    """Total consumables sent — these have no per-unit BOM, so a running
    total is the only useful number (never shown elsewhere in the app)."""
    document, buffer = doc(_title(project, "consumables sent"), wide=False)
    consumables = [r for r in summary.stock if r.kind == StoreItemKind.CONSUMABLE]
    story = heading("Consumables sent", _subtitle(project))
    story.append(metric_band([
        ("Items", str(len(consumables))),
        ("Total sent", str(sum(r.dispatched_qty for r in consumables))),
    ]))
    if not consumables:
        return _empty(document, buffer, story, "No consumables have been dispatched to this project yet.")

    rows = [["Item", "Brand", "Total dispatched"]]
    for r in consumables:
        rows.append([r.item_name, r.brand or "—", str(r.dispatched_qty)])
    story += [eyebrow("BY ITEM"), grid(rows, [90 * mm, 50 * mm, 34 * mm], right={2})]
    document.build(story)
    return buffer.getvalue()


def site_stock_report(project: Project, summary: StoreSummary) -> bytes:
    """The PDF form of what's likely physically on site right now — dispatched
    minus what's estimated consumed by installed units. Rough by design; see
    store_service.stock_summary."""
    document, buffer = doc(_title(project, "site stock"), wide=False)
    tracked = [r for r in summary.stock if r.kind == StoreItemKind.MATERIAL]
    story = heading("Site stock (estimate)", _subtitle(project, "rough estimate, not an audited ledger"))
    story.append(metric_band([
        ("Dispatched", str(summary.total_dispatched)),
        ("Est. used", str(summary.total_estimated_used)),
        ("Est. remaining", str(summary.total_remaining)),
    ]))
    if not tracked:
        return _empty(document, buffer, story, "No tracked material yet — add items and utilization first.")

    rows = [["Item", "Brand", "Dispatched", "Est. used", "Est. remaining"]]
    for r in tracked:
        rows.append([
            r.item_name, r.brand or "—",
            str(r.dispatched_qty), str(r.estimated_used_qty or 0),
            str(r.remaining_qty if r.remaining_qty is not None else 0),
        ])
    story += [
        eyebrow("BY MATERIAL"),
        grid(rows, [56 * mm, 34 * mm, 26 * mm, 26 * mm, 30 * mm], right={2, 3, 4}),
    ]
    document.build(story)
    return buffer.getvalue()
