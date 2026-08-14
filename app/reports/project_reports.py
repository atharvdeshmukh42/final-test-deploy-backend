"""The four project reports as PDF: flags, installation, dispatch, measurement.

Each takes a Project loaded with its full structure (crud.get_with_structure)
and returns PDF bytes. They share the primitives in `_base`, so the whole family
reads as one system.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from reportlab.lib.units import mm
from reportlab.platypus import Paragraph

from app.domain.enums import ItemKind, ItemStage, ItemStatus, Phase
from app.domain.installation import (
    HANDOVER_FIELD,
    SUBTASKS_BY_KIND,
    install_pct,
    is_delivered,
    is_measured,
    item_stage,
)
from app.models import Project
from app.reports._base import (
    CELL,
    DONE,
    SUB,
    TICK,
    doc,
    eyebrow,
    grid,
    heading,
    metric_band,
    money,
    project_subtitle,
)
from app.reports.statement import NA, _POLISH_COLUMNS, _field_done, _tick
from app.schemas.payout import ProjectPaymentView

# The on-site fitting steps only, per kind. Handover is its own lifecycle stage
# (see ItemStage) and gets its own column, not a spot in this funnel; retention
# is a payout holdback and never appears here.
_STAGES: dict[ItemKind, tuple[tuple[str, str], ...]] = {
    kind: tuple((t.field, t.label) for t in tasks if t.group == "phase1")
    for kind, tasks in SUBTASKS_BY_KIND.items()
}
_SHORT_STAGE = {
    "door_fitting": "Door", "screw_hardware": "Screw", "lock_fitting": "Lock",
    "other_hardware": "Other",
    "jam_1st": "Jam 1", "jam_2nd": "Jam 2", "gasket_machine": "Gasket",
}
_SHORT_POLISH = {
    "polish_filler_coat": "Filler", "polish_second_coat": "Second", "polish_final_coat": "Final",
}


@dataclass(frozen=True)
class _Row:
    floor: str
    flat: str
    kind: ItemKind
    item: object

    @property
    def type_code(self) -> str:
        return (
            getattr(self.item, "door_type", None)
            or getattr(self.item, "frame_type", None)
            or ""
        )


def _rows(project: Project, kind: ItemKind | None = None) -> Iterator[_Row]:
    for floor in project.floors:
        for flat in floor.flats:
            fn, fl = floor.floor_number or "", flat.flat_number or ""
            if kind in (None, ItemKind.DOOR):
                for door in flat.doors:
                    yield _Row(fn, fl, ItemKind.DOOR, door)
            if kind in (None, ItemKind.FRAME):
                for frame in flat.frames:
                    yield _Row(fn, fl, ItemKind.FRAME, frame)


def _subtitle(project: Project, note: str | None = None) -> str:
    return project_subtitle(project.name or f"Project #{project.id}", note)


def _title(project: Project, report: str) -> str:
    return f"{project.name or f'Project #{project.id}'} — {report}"


def _empty(document, buffer, story: list, message: str) -> bytes:
    story.append(Paragraph(message, SUB))
    document.build(story)
    return buffer.getvalue()


# --- flags -------------------------------------------------------------------


def _flag_report(project: Project, *, category: str, title: str) -> bytes:
    reasons_field = f"pending_reasons_{category}"
    timestamp_field = f"pending_timestamp_{category}"
    document, buffer = doc(_title(project, title.lower()), wide=False)
    flagged = [r for r in _rows(project) if getattr(r.item, reasons_field, None)]
    story = heading(title, _subtitle(project, f"{len(flagged)} flagged"))

    if not flagged:
        return _empty(document, buffer, story, "No items are currently flagged. ✓")

    in_meas = sum(getattr(r.item, "phase", None) == Phase.MEASUREMENT for r in flagged)
    story.append(metric_band([
        ("Flagged", str(len(flagged))),
        ("In measurement", str(in_meas)),
        ("In installation", str(len(flagged) - in_meas)),
    ]))

    # Count by reason (a flag may combine several, separated by ";").
    counts: dict[str, int] = {}
    for r in flagged:
        for reason in str(getattr(r.item, reasons_field)).split(";"):
            reason = reason.strip()
            if reason:
                counts[reason] = counts.get(reason, 0) + 1
    if counts:
        by_reason = [["Reason", "Count"]]
        by_reason += [[k, str(v)] for k, v in sorted(counts.items(), key=lambda x: -x[1])]
        story += [eyebrow("BY REASON"), grid(by_reason, [130 * mm, 24 * mm], right={1})]

    rows = [["Floor", "Flat", "Type", "Kind", "Phase", "Reason", "Flagged", "Status"]]
    for r in flagged:
        ts = getattr(r.item, timestamp_field, None)
        rows.append([
            r.floor, r.flat, r.type_code, r.kind.value.title(),
            getattr(r.item, "phase", "") or "",
            Paragraph(str(getattr(r.item, reasons_field)), SUB),
            f"{ts:%d %b %Y}" if ts else "",
            getattr(r.item, "status", "") or "",
        ])
    widths = [14, 14, 14, 14, 22, 46, 20, 24]
    story += [eyebrow("FLAGGED ITEMS"), grid(rows, [w * mm for w in widths])]
    document.build(story)
    return buffer.getvalue()


def builder_flag_report(project: Project) -> bytes:
    return _flag_report(project, category="builder", title="Builder flag report")


def carpenter_flag_report(project: Project) -> bytes:
    return _flag_report(project, category="carpenter", title="Carpenter flag report")


# --- installation ------------------------------------------------------------


def installation_report(project: Project, payment_view: ProjectPaymentView) -> bytes:
    document, buffer = doc(_title(project, "installation"), wide=True)
    all_rows = list(_rows(project))
    awaiting_handover = sum(item_stage(r.item) == ItemStage.HANDOVER for r in all_rows)
    done = sum(getattr(r.item, "status", None) == ItemStatus.CHECKED_DONE for r in all_rows)
    story = heading("Installation report", _subtitle(project))
    story.append(metric_band([
        ("Items", str(len(all_rows))),
        ("Awaiting handover", str(awaiting_handover)),
        ("Checked & Done", str(done)),
    ]))

    if not all_rows:
        return _empty(document, buffer, story, "This project has no items yet.")

    for kind in (ItemKind.DOOR, ItemKind.FRAME):
        story += _install_section(project, kind, payment_view)
    document.build(story)
    return buffer.getvalue()


def _install_section(project: Project, kind: ItemKind, payment_view: ProjectPaymentView) -> list:
    rows = [r for r in _rows(project, kind) if is_delivered(r.item) or _any_stage(r, kind)]
    label = "Doors" if kind is ItemKind.DOOR else "Frames"
    stages = _STAGES[kind]
    total = sum(1 for _ in _rows(project, kind))
    if total == 0:
        return []

    # Compact funnel: how many of this kind have cleared each stage.
    funnel = [["Stage", "Done", "Of"]]
    for field, lbl in stages:
        n = sum(1 for r in _rows(project, kind) if getattr(r.item, field, False))
        funnel.append([lbl, str(n), str(total)])
    out: list = [eyebrow(f"{label.upper()} — stage funnel"),
                 grid(funnel, [60 * mm, 20 * mm, 20 * mm], right={1, 2})]

    if not rows:
        out.append(Paragraph("No deliveries or fittings recorded yet.", SUB))
        return out

    # Merge in the payment statement's columns (mortise lock / polish coats /
    # retention / expected / earned) so this one report shows everything —
    # fitting progress and money together. Items with no rate card entry have
    # no payout row at all; they still show their fitting ticks (those come
    # straight off the item) but the money-side columns read "—"/NA.
    payout_by_id = {row.id: row for row in payment_view.items if row.item_kind == kind}
    has_mortise = kind is ItemKind.DOOR and any(
        s.stream == "mortise" for row in payout_by_id.values() for s in row.streams
    )
    has_polish = kind is ItemKind.DOOR and any(
        s.stream == "polish" for row in payout_by_id.values() for s in row.streams
    )
    retention_task = next((t for t in SUBTASKS_BY_KIND[kind] if t.retention), None)

    header = ["Floor", "Flat", "Type"] + [_SHORT_STAGE.get(f, f) for f, _ in stages]
    if has_mortise:
        header.append("Mortise")
    if has_polish:
        header += [_SHORT_POLISH.get(field, lbl) for field, lbl in _POLISH_COLUMNS]
    header.append("Handover")
    if retention_task:
        header.append("Retention")
    header += ["Progress", "Status", "Expected", "Earned"]

    table = [header]
    for r in rows:
        payout = payout_by_id.get(r.item.id)
        ticks = [Paragraph(DONE, TICK) if getattr(r.item, f, False) else "" for f, _ in stages]
        row_cells = [r.floor, r.flat, r.type_code, *ticks]
        if has_mortise:
            mortise = next((s for s in payout.streams if s.stream == "mortise"), None) if payout else None
            row_cells.append(_tick(_field_done(mortise.fittings, "lock_fitting")) if mortise else Paragraph(NA, TICK))
        if has_polish:
            polish = next((s for s in payout.streams if s.stream == "polish"), None) if payout else None
            for field, _lbl in _POLISH_COLUMNS:
                row_cells.append(_tick(_field_done(polish.fittings, field)) if polish else Paragraph(NA, TICK))
        row_cells.append(Paragraph(DONE, TICK) if getattr(r.item, HANDOVER_FIELD, False) else "")
        if retention_task:
            row_cells.append(Paragraph(DONE, TICK) if getattr(r.item, retention_task.field, False) else "")
        row_cells += [
            f"{install_pct(r.item, kind)}%", getattr(r.item, "status", "") or "",
            money(payout.expected_paise) if payout else "—",
            money(payout.earned_paise) if payout else "—",
        ]
        table.append(row_cells)

    lead = [15 * mm, 16 * mm, 16 * mm]
    tick_cols = len(header) - 3 - 4  # everything between Type and Progress/Status/Expected/Earned
    fit = [14 * mm for _ in range(tick_cols)]
    tail = [14 * mm, 18 * mm, 20 * mm, 20 * mm]
    right = {len(header) - 4, len(header) - 2, len(header) - 1}
    out += [
        eyebrow(f"{label.upper()} — fitting detail"),
        grid(table, lead + fit + tail, right=right),
    ]
    return out


def _any_stage(row: _Row, kind: ItemKind) -> bool:
    return any(getattr(row.item, f, False) for f, _ in _STAGES[kind])


def _dim(value: float | None) -> str:
    return "—" if value is None else f"{value:g}"


# --- frame standard ------------------------------------------------------------

_FRAME_STYLE_LABEL = {
    "standard": "Standard",
    "wall_to_wall": "Wall to Wall",
    "half": "Half",
}


def frame_standard_report(project: Project) -> bytes:
    """Frames only: each frame's classification (Standard / Wall to Wall /
    Half) alongside its wall width. A new, standalone report — does not
    change measurement_report or any other existing report."""
    document, buffer = doc(_title(project, "frame standard"), wide=False)
    rows = list(_rows(project, ItemKind.FRAME))
    story = heading("Frame standard report", _subtitle(project))
    story.append(metric_band([
        ("Frames", str(len(rows))),
        ("Wall width set", str(sum(1 for r in rows if getattr(r.item, "wall_width", None) is not None))),
    ]))

    if not rows:
        return _empty(document, buffer, story, "This project has no frames yet.")

    table = [["Floor", "Flat", "Type", "Frame Style", "Wall Width", "Unit"]]
    for r in rows:
        style = getattr(r.item, "frame_style", None)
        table.append([
            r.floor, r.flat, r.type_code,
            _FRAME_STYLE_LABEL.get(style, "—"),
            _dim(getattr(r.item, "wall_width", None)),
            getattr(r.item, "unit", None) or "mm",
        ])
    widths = [18, 18, 22, 28, 24, 16]
    story += [eyebrow("FRAMES"), grid(table, [w * mm for w in widths], right={4})]
    document.build(story)
    return buffer.getvalue()


# --- taken/remaining-style reports ---------------------------------------------
#
# Unlike measurement_report (one row per door/frame), these group by flat: one
# row per Floor+Flat, with every matching door/frame's type code folded into a
# single Doors/Frames cell instead of spreading across many rows. Measurement
# and dispatch status both boil down to "does this predicate hold for the
# item", so one grouped-table builder serves both pairs of reports.


def _grouped_by_flat_report(
    project: Project,
    *,
    predicate: Callable[[object], bool],
    title: str,
    none_message: str,
) -> bytes:
    document, buffer = doc(_title(project, title.lower()), wide=False)
    all_rows = list(_rows(project))
    match_rows = [r for r in all_rows if predicate(r.item)]
    story = heading(title, _subtitle(project))
    story.append(metric_band([
        ("Items", str(len(all_rows))),
        ("Doors", str(sum(1 for r in match_rows if r.kind is ItemKind.DOOR))),
        ("Frames", str(sum(1 for r in match_rows if r.kind is ItemKind.FRAME))),
    ]))

    if not all_rows:
        return _empty(document, buffer, story, "This project has no items yet.")
    if not match_rows:
        return _empty(document, buffer, story, none_message)

    by_flat: dict[tuple[str, str], dict[ItemKind, list[str]]] = {}
    for r in match_rows:
        bucket = by_flat.setdefault((r.floor, r.flat), {ItemKind.DOOR: [], ItemKind.FRAME: []})
        bucket[r.kind].append(r.type_code)

    table = [["Floor", "Flat", "Doors", "Frames"]]
    for (floor, flat), bucket in by_flat.items():
        table.append([
            floor, flat,
            Paragraph(", ".join(bucket[ItemKind.DOOR]) or "—", CELL),
            Paragraph(", ".join(bucket[ItemKind.FRAME]) or "—", CELL),
        ])
    story += [eyebrow("BY FLAT"), grid(table, [20 * mm, 20 * mm, 67 * mm, 67 * mm])]
    document.build(story)
    return buffer.getvalue()


def measurements_taken_report(project: Project) -> bytes:
    return _grouped_by_flat_report(
        project, predicate=is_measured, title="Measurements taken",
        none_message="No items are measured yet.",
    )


def measurements_remaining_report(project: Project) -> bytes:
    return _grouped_by_flat_report(
        project, predicate=lambda item: not is_measured(item), title="Measurements remaining",
        none_message="Every item has been measured. ✓",
    )


def dispatch_done_report(project: Project) -> bytes:
    return _grouped_by_flat_report(
        project, predicate=is_delivered, title="Dispatch done",
        none_message="No items have been dispatched yet.",
    )


def dispatch_remaining_report(project: Project) -> bytes:
    """Only items that are measured but not yet dispatched — an item that
    hasn't even been measured yet doesn't belong here."""
    return _grouped_by_flat_report(
        project,
        predicate=lambda item: is_measured(item) and not is_delivered(item),
        title="Dispatch remaining",
        none_message="Every measured item has been dispatched. ✓",
    )


# --- installation stages, floor & flat wise -------------------------------------

_STAGE_LABEL = {
    ItemStage.MEASUREMENT: "Measurement",
    ItemStage.NOT_DISPATCHED: "Not dispatched",
    ItemStage.INSTALLATION: "Installation",
    ItemStage.HANDOVER: "Handover",
    ItemStage.COMPLETED: "Completed",
}
_STAGE_ORDER = list(_STAGE_LABEL)


def installation_stages_report(project: Project) -> bytes:
    """Where every door/frame currently sits in the lifecycle (Measurement ->
    Not dispatched -> Installation -> Handover -> Completed), floor and flat
    wise: a stage summary, then one row per Floor+Flat+Stage that actually has
    items in it, with the matching type codes folded into a single Doors/Frames
    cell — the same grouping the taken/remaining reports use, generalised from
    a two-way split to the full five-stage lifecycle."""
    document, buffer = doc(_title(project, "installation stages"), wide=False)
    all_rows = list(_rows(project))
    story = heading("Installation stages report", _subtitle(project))
    story.append(metric_band([("Items", str(len(all_rows)))]))

    if not all_rows:
        return _empty(document, buffer, story, "This project has no items yet.")

    summary = [["Stage", "Doors", "Frames", "Total"]]
    for stage in _STAGE_ORDER:
        doors = sum(1 for r in all_rows if r.kind is ItemKind.DOOR and item_stage(r.item) == stage)
        frames = sum(1 for r in all_rows if r.kind is ItemKind.FRAME and item_stage(r.item) == stage)
        summary.append([_STAGE_LABEL[stage], str(doors), str(frames), str(doors + frames)])
    story += [eyebrow("STAGE SUMMARY"),
              grid(summary, [50 * mm, 24 * mm, 24 * mm, 24 * mm], right={1, 2, 3})]

    by_flat: dict[tuple[str, str], dict[ItemStage, dict[ItemKind, list[str]]]] = {}
    for r in all_rows:
        stages = by_flat.setdefault((r.floor, r.flat), {})
        bucket = stages.setdefault(item_stage(r.item), {ItemKind.DOOR: [], ItemKind.FRAME: []})
        bucket[r.kind].append(r.type_code)

    table = [["Floor", "Flat", "Stage", "Doors", "Frames"]]
    for (floor, flat), stages in by_flat.items():
        for stage in _STAGE_ORDER:
            bucket = stages.get(stage)
            if bucket is None:
                continue
            table.append([
                floor, flat, _STAGE_LABEL[stage],
                Paragraph(", ".join(bucket[ItemKind.DOOR]) or "—", CELL),
                Paragraph(", ".join(bucket[ItemKind.FRAME]) or "—", CELL),
            ])
    story += [eyebrow("BY FLOOR / FLAT"),
              grid(table, [16 * mm, 16 * mm, 26 * mm, 58 * mm, 58 * mm])]
    document.build(story)
    return buffer.getvalue()


# --- door opening --------------------------------------------------------------


def door_opening_report(project: Project) -> bytes:
    """Doors only, grouped by flat: which door types in that flat open left,
    which open right. A door whose opening side hasn't been recorded simply
    doesn't appear in either column — it isn't "not set", it's not relevant
    yet (e.g. not measured)."""
    document, buffer = doc(_title(project, "door opening"), wide=False)
    rows = list(_rows(project, ItemKind.DOOR))
    left = [r for r in rows if getattr(r.item, "opening_side", None) == "left"]
    right = [r for r in rows if getattr(r.item, "opening_side", None) == "right"]
    story = heading("Door opening report", _subtitle(project))
    story.append(metric_band([
        ("Doors", str(len(rows))),
        ("Left", str(len(left))),
        ("Right", str(len(right))),
    ]))

    if not rows:
        return _empty(document, buffer, story, "This project has no doors yet.")
    if not left and not right:
        return _empty(document, buffer, story, "No doors have an opening side recorded yet.")

    by_flat: dict[tuple[str, str], dict[str, list[str]]] = {}
    for side, side_rows in (("left", left), ("right", right)):
        for r in side_rows:
            bucket = by_flat.setdefault((r.floor, r.flat), {"left": [], "right": []})
            bucket[side].append(r.type_code)

    table = [["Floor", "Flat", "Left Opening", "Right Opening"]]
    for (floor, flat), bucket in by_flat.items():
        table.append([
            floor, flat,
            Paragraph(", ".join(bucket["left"]) or "—", CELL),
            Paragraph(", ".join(bucket["right"]) or "—", CELL),
        ])
    story += [eyebrow("BY FLAT"), grid(table, [20 * mm, 20 * mm, 67 * mm, 67 * mm])]
    document.build(story)
    return buffer.getvalue()


