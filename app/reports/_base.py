"""Shared building blocks for the PDF reports.

A minimal, professional look: light hairlines, a muted grey for labels, ink for
values. Money is rendered as "Rs." because the built-in Type-1 fonts don't carry
the rupee glyph. Every report in this package builds on these primitives so they
stay visually consistent.
"""

import io
from datetime import date

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1d1d1f")
MUTED = colors.HexColor("#6e6e73")
FAINT = colors.HexColor("#98989d")
LINE = colors.HexColor("#e5e5ea")
TINT = colors.HexColor("#f5f5f7")

_styles = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=_styles["Title"], fontSize=19, textColor=INK, spaceAfter=2,
                    alignment=0)
SUB = ParagraphStyle("Sub", parent=_styles["Normal"], fontSize=9.5, textColor=MUTED)
EYEBROW = ParagraphStyle("Eyebrow", parent=_styles["Normal"], fontSize=8, textColor=MUTED,
                         spaceBefore=12, spaceAfter=5, leading=10)
CELL = ParagraphStyle("Cell", parent=_styles["Normal"], fontSize=8.5, textColor=INK, leading=11)
TICK = ParagraphStyle("Tick", parent=_styles["Normal"], fontSize=9, textColor=INK,
                      alignment=TA_CENTER)
DONE = "✓"  # tick = completed

DIM_MM = mm


def money(paise: int | None) -> str:
    return "—" if paise is None else f"Rs. {paise / 100:,.2f}"


def grid(rows: list[list], widths: list[float], *, right: set[int] | None = None) -> Table:
    """The standard report table: a muted header rule, faint row lines, tight rows."""
    right = right or set()
    table = Table(rows, colWidths=widths, hAlign="LEFT", repeatRows=1)
    style = [
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("TEXTCOLOR", (0, 1), (-1, -1), INK),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, INK),
        ("LINEBELOW", (0, 1), (-1, -2), 0.4, LINE),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("FONTSIZE", (0, 0), (-1, 0), 7.5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for c in right:
        style.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    table.setStyle(TableStyle(style))
    return table


def spanning_grid(
    rows: list[list],
    widths: list[float],
    *,
    header_rows: int,
    spans: list[tuple[int, int, int]] = (),
) -> Table:
    """Like `grid`, but for a multi-row header with grouped columns — e.g. one
    door type's name spanning its own Height/Width sub-columns. `spans` is a
    list of (row, first_col, last_col) ranges to merge, all within the header."""
    table = Table(rows, colWidths=widths, hAlign="LEFT", repeatRows=header_rows)
    style = [
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("TEXTCOLOR", (0, header_rows), (-1, -1), INK),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, header_rows - 1), (-1, header_rows - 1), 0.75, INK),
        ("LINEBELOW", (0, header_rows), (-1, -2), 0.4, LINE),
        ("TEXTCOLOR", (0, 0), (-1, header_rows - 1), MUTED),
        ("ALIGN", (0, 0), (-1, header_rows - 1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for row, c0, c1 in spans:
        style.append(("SPAN", (c0, row), (c1, row)))
    table.setStyle(TableStyle(style))
    return table


def metric_band(cells: list[tuple[str, str]]) -> Table:
    """A tinted row of big-number metrics: [(label, value), ...]."""
    width = 174 / len(cells) * mm
    rows = [[c[0] for c in cells], [c[1] for c in cells]]
    table = Table(rows, colWidths=[width] * len(cells), hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), TINT),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("FONTSIZE", (0, 1), (-1, 1), 15),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 1), (-1, 1), INK),
        ("TOPPADDING", (0, 0), (-1, 0), 8),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("LINEAFTER", (0, 0), (-2, -1), 0.5, LINE),
    ]))
    return table


def doc(title: str, *, wide: bool) -> tuple[SimpleDocTemplate, io.BytesIO]:
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=landscape(A4) if wide else A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=16 * mm,
        title=title,
    )
    return document, buffer


def heading(title: str, subtitle: str) -> list:
    return [Paragraph(title, H1), Paragraph(subtitle, SUB), Spacer(1, 8)]


def eyebrow(text: str) -> Paragraph:
    return Paragraph(text, EYEBROW)


def project_subtitle(project_name: str, extra: str | None = None) -> str:
    tail = f"  ·  generated {date.today():%d %b %Y}"
    return f"{project_name}" + (f"  ·  {extra}" if extra else "") + tail
