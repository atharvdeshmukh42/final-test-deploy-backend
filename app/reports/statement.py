"""Contractor payment statements as PDF.

A minimal, professional layout built with reportlab's platypus. A filled dot
marks a completed fitting. The generic primitives live in `_base`; this module
adds only the statement-specific tables.
"""

from datetime import date

from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from app.models import Contractor, ContractorPayment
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
)
from app.schemas.payout import ContractorPaymentRead, ContractorPayoutRead, ProjectPaymentView

_SHORT = {
    "door_fitting": "Door", "screw_hardware": "Screw", "lock_fitting": "Lock",
    "other_hardware": "Other", "checking_handover": "Handover", "balance_6m": "Retention",
    "jam_1st": "Jam 1", "jam_2nd": "Jam 2", "gasket_machine": "Gasket",
}

# Doors only: mirrors ProjectPaymentPage's POLISH_COLUMNS on the frontend, so
# the printed statement shows the same three coat ticks as the in-app table.
_POLISH_COLUMNS = (
    ("polish_filler_coat", "Filler coat"),
    ("polish_second_coat", "Second coat"),
    ("polish_final_coat", "Final coat"),
)
NA = "×"  # not applicable — this door's type has no mortise lock / polish


def _summary(earned: int, paid: int, balance: int):
    return metric_band([
        ("Earned", money(earned)), ("Paid", money(paid)), ("Balance", money(balance)),
    ])


def _scoped_items(
    view: ProjectPaymentView, contractor_id: int | None, kind_value: str | None = None
) -> list:
    """The item rows a statement should show.

    A project split between contractors produces one statement each, and each
    must show only its own contractor's items — another's floors are neither
    their business nor part of what they are owed.
    """
    items = view.items if contractor_id is None else [
        i for i in view.items if i.contractor_id == contractor_id
    ]
    if kind_value is not None:
        items = [i for i in items if i.item_kind.value == kind_value]
    return items


def _handover_note(section) -> list:
    """Called out rather than buried in the total: money frozen when work was
    handed on is earned but no longer accruing, and a contractor reading a
    figure larger than their remaining items explain needs to see why."""
    if not section or not section.credited_paise:
        return []
    return [
        eyebrow("HANDOVER"),
        Paragraph(
            f"{money(section.credited_paise)} of the earned total was frozen when work "
            "was handed to another contractor. It covers progress made before the "
            "handover and is not affected by later work on those items.",
            SUB,
        ),
    ]


def _payments_block(payments: list[ContractorPayment | ContractorPaymentRead],
                    names: dict[int, str] | None) -> list:
    if not payments:
        return [eyebrow("PAYMENT HISTORY"), Paragraph("No payments recorded.", SUB)]
    show_project = names is not None
    header = ["Date"] + (["Project"] if show_project else []) + ["Amount", "Note"]
    rows = [header]
    for p in payments:
        row = [f"{p.paid_on:%d %b %Y}"]
        if show_project:
            row.append(names.get(p.project_id, f"#{p.project_id}"))
        row += [money(p.amount_paise), p.note or ""]
        rows.append(row)
    widths = [26 * mm] + ([56 * mm] if show_project else []) + [34 * mm, 50 * mm]
    return [eyebrow("PAYMENT HISTORY"), grid(rows, widths, right={len(header) - 2})]


def _tick(done: bool) -> Paragraph:
    return Paragraph(DONE if done else "", TICK)


def _field_done(fittings, field: str) -> bool:
    return next((f.done for f in fittings if f.field == field), False)


def _item_table(
    view: ProjectPaymentView, kind_value: str, contractor_id: int | None = None
) -> list:
    """Mirrors ProjectPaymentPage's ItemTable on the frontend: the base fitting
    ticks, plus — for doors with a priced mortise-lock or polish add-on — a
    separate Mortise Lock column (the same Lock Fitting tick, pulled out and
    tinted so it reads alongside its own payout stream) and three polish coat
    columns, each showing × for doors of a type that doesn't have that add-on
    rather than leaving it looking merely undone."""
    items = _scoped_items(view, contractor_id, kind_value)
    if not items:
        return []
    phase1 = [f for f in items[0].fittings if f.field != "checking_handover" and not f.retention]
    handover = next((f for f in items[0].fittings if f.field == "checking_handover"), None)
    retention = next((f for f in items[0].fittings if f.retention), None)
    has_mortise = any(s.stream == "mortise" for it in items for s in it.streams)
    has_polish = any(s.stream == "polish" for it in items for s in it.streams)

    header = ["Floor", "Flat", "Type"] + [_SHORT.get(f.field, f.label) for f in phase1]
    if has_mortise:
        header.append("Mortise Lock")
    if has_polish:
        header += [label for _, label in _POLISH_COLUMNS]
    if handover:
        header.append(_SHORT.get(handover.field, handover.label))
    if retention:
        header.append(_SHORT.get(retention.field, retention.label))
    header += ["Expected", "Earned"]

    rows = [header]
    for it in items:
        mortise_stream = next((s for s in it.streams if s.stream == "mortise"), None)
        polish_stream = next((s for s in it.streams if s.stream == "polish"), None)
        row = [it.floor_number or "", it.flat_number or "", it.type_code or ""]
        row += [_tick(_field_done(it.fittings, f.field)) for f in phase1]
        if has_mortise:
            row.append(
                _tick(_field_done(mortise_stream.fittings, "lock_fitting"))
                if mortise_stream else Paragraph(NA, TICK)
            )
        if has_polish:
            for field, _label in _POLISH_COLUMNS:
                row.append(
                    _tick(_field_done(polish_stream.fittings, field))
                    if polish_stream else Paragraph(NA, TICK)
                )
        if handover:
            row.append(_tick(_field_done(it.fittings, handover.field)))
        if retention:
            row.append(_tick(_field_done(it.fittings, retention.field)))
        row += [money(it.expected_paise), money(it.earned_paise)]
        rows.append(row)

    lead = [15 * mm, 16 * mm, 16 * mm]
    tick_cols = len(header) - 3 - 2  # everything between Type and Expected
    fit = [14 * mm for _ in range(tick_cols)]
    money_w = [26 * mm, 26 * mm]
    right = {len(header) - 1, len(header) - 2}
    label = "Doors" if kind_value == "door" else "Frames"
    return [
        eyebrow(f"{label.upper()} — fitting progress"),
        grid(rows, lead + fit + money_w, right=right),
    ]


def contractor_statement(
    contractor: Contractor, payout: ContractorPayoutRead, payments: list[ContractorPayment]
) -> bytes:
    names = {p.project_id: (p.project_name or f"#{p.project_id}") for p in payout.projects}
    document, buffer = doc("Payment statement", wide=False)

    # Scope earns a column: on a split project "Floors 1-4" is the difference
    # between this line being the whole job and a quarter of it.
    project_rows = [["Project", "Scope", "Earned", "Paid", "Balance"]]
    for line in payout.projects:
        project_rows.append([
            Paragraph(line.project_name or f"#{line.project_id}", CELL),
            Paragraph(line.scope_label or "—", CELL),
            money(line.total_paise), money(line.paid_paise), money(line.balance_paise),
        ])

    story = [
        *heading(
            "Payment statement",
            f"{contractor.name}"
            + (f"  ·  {contractor.company}" if contractor.company else "")
            + f"  ·  generated {date.today():%d %b %Y}",
        ),
        _summary(payout.total_paise, payout.paid_paise, payout.balance_paise),
        eyebrow("BY PROJECT"),
        grid(project_rows, [50 * mm, 34 * mm, 32 * mm, 32 * mm, 32 * mm], right={2, 3, 4}),
        Spacer(1, 2),
        *_payments_block(payments, names),
    ]
    document.build(story)
    return buffer.getvalue()


def _addon_streams_table(view: ProjectPaymentView, contractor_id: int | None = None) -> list:
    """Door-wise progression: for any door with a mortise-lock and/or polish
    add-on, one row per revenue stream (Base / Mortise Lock / Polish) so the
    printed statement shows the same three parallel payout tracks as the
    in-app payment view, not just a blended total."""
    rows: list[list] = []
    for it in _scoped_items(view, contractor_id):
        if it.item_kind.value != "door" or len(it.streams) <= 1:
            continue
        for s in it.streams:
            rows.append([
                it.floor_number or "", it.flat_number or "", it.type_code or "",
                s.label, f"{s.progress_pct}%", money(s.expected_paise), money(s.earned_paise),
            ])
    if not rows:
        return []
    header = ["Floor", "Flat", "Type", "Stream", "Progress", "Expected", "Earned"]
    widths = [14 * mm, 15 * mm, 15 * mm, 28 * mm, 20 * mm, 24 * mm, 24 * mm]
    return [
        eyebrow("DOOR-WISE PROGRESSION — base / mortise lock / polish"),
        grid([header, *rows], widths, right={4, 5, 6}),
    ]


def project_statement(view: ProjectPaymentView, contractor_id: int | None = None) -> bytes:
    """One project's statement. With `contractor_id`, everything — the totals,
    the ledger and the item tables — is that contractor's share of a project
    they may be sharing with others."""
    section = next(
        (s for s in view.contractors if s.contractor_id == contractor_id), None
    ) if contractor_id is not None else None

    if section is not None:
        who = section.contractor_name or f"Contractor #{contractor_id}"
        earned, paid, balance = section.earned_paise, section.paid_paise, section.balance_paise
        payments = section.payments
    else:
        who = view.contractor_name or "Unassigned"
        earned, paid, balance = view.earned_paise, view.paid_paise, view.balance_paise
        payments = view.payments

    document, buffer = doc("Project payment statement", wide=True)
    story = [
        *heading(
            view.project_name or f"Project #{view.project_id}",
            f"{who}  ·  generated {date.today():%d %b %Y}",
        ),
        _summary(earned, paid, balance),
        *_handover_note(section),
        *_payments_block(payments, None),
        *_item_table(view, "door", contractor_id),
        *_item_table(view, "frame", contractor_id),
        *_addon_streams_table(view, contractor_id),
    ]
    document.build(story)
    return buffer.getvalue()
