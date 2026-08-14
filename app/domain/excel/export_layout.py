"""Pure layout for the exported building-plan / frame-report spreadsheets.

Two shapes are produced:

* the **wide** grid (`build_grid`) mirrors the planner's per-flat report — one row
  per flat, a Height/Width block per type, 'N.A' where a flat lacks a type;
* the **long** grid (`build_long_grid`) mirrors the planner's import template — one
  row per item with an explicit "Door Type" column, and a reference list of the
  project's available types down column A.

No openpyxl, no database here — just the shape.
"""

from dataclasses import dataclass, field
from datetime import date

from app.domain.catalog import TYPE_CODES_BY_KIND
from app.domain.enums import ItemKind
from app.domain.installation import site_sheet_subtasks

# (column label, model attribute) per type, in the order the standard lays them out.
_FIELDS: dict[ItemKind, tuple[tuple[str, str], ...]] = {
    ItemKind.DOOR: (("Height", "height"), ("Width", "width")),
    ItemKind.FRAME: (("Wall Width", "wall_width"), ("Height", "height"), ("Width", "width")),
}
# Leading columns before the type blocks. Doors carry a "No of doors" count.
_LEAD: dict[ItemKind, tuple[str, ...]] = {
    ItemKind.DOOR: ("No of doors", "Floor no.", "Flat No."),
    ItemKind.FRAME: ("Floor no.", "Flat No."),
}
_ORDER_LABEL: dict[ItemKind, str] = {
    ItemKind.DOOR: "Sales Order No.",
    ItemKind.FRAME: "Frame Order No.",
}
NA = "N.A"


@dataclass(frozen=True)
class FlatExport:
    floor_number: str
    flat_number: str
    # type_code -> {attribute: value}; a present-but-unmeasured type maps to {}.
    items: dict[str, dict[str, float]] = field(default_factory=dict)


def ordered_types(kind: ItemKind, flats: list[FlatExport]) -> list[str]:
    """Types present across the project's flats: catalog order first, extras after."""
    present: set[str] = set()
    for flat in flats:
        present |= set(flat.items)
    catalog = TYPE_CODES_BY_KIND[kind]
    return [c for c in catalog if c in present] + sorted(c for c in present if c not in catalog)


def available_types(kind: ItemKind, flats: list[FlatExport]) -> list[str]:
    """Every type a flat *could* have — the full catalog, plus any extra codes the
    project already uses that aren't in it. This is the reference list shown down
    column A of the import template, so it stays complete regardless of what the
    project currently contains."""
    present: set[str] = set()
    for flat in flats:
        present |= set(flat.items)
    catalog = TYPE_CODES_BY_KIND[kind]
    return [*catalog, *sorted(c for c in present if c not in catalog)]


def build_grid(
    kind: ItemKind,
    *,
    building: str | None,
    reference: str,
    unit: str,
    flats: list[FlatExport],
) -> list[list[object]]:
    """The full sheet as rows of cells: meta row, type-code row, field-label row,
    then one row per flat."""
    types = ordered_types(kind, flats)
    fields = _FIELDS[kind]
    lead = _LEAD[kind]

    meta_row: list[object] = [
        "Building",
        building or "-",
        _ORDER_LABEL[kind],
        reference,
        "Unit",
        unit,
    ]

    type_row: list[object] = list(lead)
    field_row: list[object] = [None] * len(lead)
    for code in types:
        type_row.append(code)
        type_row.extend([None] * (len(fields) - 1))
        field_row.extend(label for label, _ in fields)

    grid: list[list[object]] = [meta_row, type_row, field_row]

    for flat in flats:
        row: list[object] = []
        if kind is ItemKind.DOOR:
            row.append(len(flat.items))
        row.append(flat.floor_number)
        row.append(flat.flat_number)
        for code in types:
            if code in flat.items:
                values = flat.items[code]
                row.extend(values.get(attr) for _, attr in fields)
            else:
                # Type does not exist for this flat.
                row.extend([NA] * len(fields))
        grid.append(row)

    return grid


# --- long / import-template layout -------------------------------------------

# Frames carry an explicit metadata row and no SOID marker; doors carry the SOID
# marker in the header's trailing cell and no metadata row.
_LONG_FLOOR_LABEL: dict[ItemKind, str] = {
    ItemKind.DOOR: "Floor no.",
    ItemKind.FRAME: "Floor No.",
}


def build_long_grid(
    kind: ItemKind,
    *,
    building: str | None,
    reference: str,
    flats: list[FlatExport],
) -> list[list[object]]:
    """One row per item, matching the planner's import template.

    Column A lists every available type (a reference/dropdown source), kept
    complete regardless of the project's contents; columns B+ hold the flattened
    items: Door Type, Floor, Flat, then dimensions. The two are independent
    vertical lists, so the sheet is as tall as the longer of them.
    """
    avail = available_types(kind, flats)
    fields = _FIELDS[kind]
    field_labels = [label for label, _ in fields]

    header = ["Avail. Door Types", "Door Type", _LONG_FLOOR_LABEL[kind], "Flat No.", *field_labels]

    grid: list[list[object]] = []
    if kind is ItemKind.FRAME:
        grid.append(["Building", building or "-", "Frame Order No.", reference, None, None, None])
    grid.append(header)

    # Flatten items in floor/flat/type order.
    items: list[tuple[str, str, str, dict[str, float]]] = []
    for flat in flats:
        for type_code, values in flat.items.items():
            items.append((type_code, flat.floor_number, flat.flat_number, values))

    for i in range(max(len(avail), len(items))):
        col_a = avail[i] if i < len(avail) else None
        if i < len(items):
            type_code, floor, flat_no, values = items[i]
            data = [type_code, floor, flat_no, *(values.get(attr) for _, attr in fields)]
        else:
            data = [None, None, None, *[None] * len(fields)]
        grid.append([col_a, *data])

    return grid


# --- site sheet layout (offline field round-trip) -----------------------------


@dataclass(frozen=True)
class SiteItemExport:
    """One item's current state, as the offline field app should see it.

    `dimensions` carries the *raw* value a surveyor would read off a tape — for
    doors, the stored value has the project's standard tolerance already
    deducted, so it is added back here (mirrors the web app's own
    `MeasurementDialog.initialValues`). `checklist` holds every sub-task for
    this item's kind, `True`/`False`, never omitted (unlike the import side,
    where an absent value means "no change")."""

    dimensions: dict[str, float | None]
    dispatched_on: date | None
    checklist: dict[str, bool]
    pending_reasons_builder: str | None = None
    pending_reasons_carpenter: str | None = None
    # The two classification fields captured alongside dimensions in the web
    # app's measurement dialog — one per kind, so only one is ever populated.
    opening_side: str | None = None
    frame_style: str | None = None


@dataclass(frozen=True)
class SiteFlatExport:
    floor_number: str
    flat_number: str
    items: dict[str, SiteItemExport] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameStandardRow:
    """One frame's classification, for the standalone frame-standard export.
    Independent of _FIELDS/_ATTRS — does not affect any other export shape."""

    floor_number: str
    flat_number: str
    type_code: str
    frame_style: str | None
    wall_width: float | None
    unit: str | None


_FRAME_STYLE_LABEL = {
    "standard": "Standard",
    "wall_to_wall": "Wall to Wall",
    "half": "Half",
}

_OPENING_SIDE_LABEL = {"left": "Left", "right": "Right"}

# The per-kind classification column carried on the site sheet, alongside the
# dimensions it is captured with. The header is deliberately "Frame Style" and
# not "Frame Type" — the latter normalises to `frametype`, which site_sheet's
# `_TYPE_LABELS` already claims for the room-code column. The field app shows
# it under the web app's own "Frame type" wording; only the header differs.
_CLASSIFICATION: dict[ItemKind, tuple[str, str, dict[str, str]]] = {
    ItemKind.DOOR: ("Opening Side", "opening_side", _OPENING_SIDE_LABEL),
    ItemKind.FRAME: ("Frame Style", "frame_style", _FRAME_STYLE_LABEL),
}


def build_frame_standard_grid(rows: list[FrameStandardRow]) -> list[list[object]]:
    """One row per frame: floor/flat/type, its Standard/Wall-to-Wall/Half
    classification, and wall width. A brand-new report shape — building_grid,
    build_long_grid and build_site_grid are untouched."""
    header = ["Floor No.", "Flat No.", "Type", "Frame Style", "Wall Width", "Unit"]
    grid: list[list[object]] = [header]
    for r in rows:
        grid.append([
            r.floor_number, r.flat_number, r.type_code,
            _FRAME_STYLE_LABEL.get(r.frame_style or "", "—"),
            r.wall_width, r.unit or "mm",
        ])
    return grid


def build_site_grid(kind: ItemKind, *, flats: list[SiteFlatExport]) -> list[list[object]]:
    """One row per item: Floor/Flat/Type, dimensions, this kind's classification
    (opening side / frame style), dispatch date (reference only), then one
    boolean column per installation sub-task."""
    fields = _FIELDS[kind]
    subtasks = site_sheet_subtasks(kind)
    class_label, class_attr, class_values = _CLASSIFICATION[kind]

    header = [
        "Floor No.", "Flat No.", "Type",
        *(label for label, _ in fields),
        class_label,
        "Dispatched On",
        "Builder Flag",
        "Carpenter Flag",
        *(t.label for t in subtasks),
    ]
    grid: list[list[object]] = [header]

    for flat in flats:
        for type_code, item in flat.items.items():
            row: list[object] = [flat.floor_number, flat.flat_number, type_code]
            row.extend(item.dimensions.get(attr) for _, attr in fields)
            # Blank, not a dash: an unset classification must round-trip back
            # as "no value" rather than as an unparseable string.
            row.append(class_values.get(getattr(item, class_attr) or "", ""))
            row.append(item.dispatched_on)
            row.append(item.pending_reasons_builder or "")
            row.append(item.pending_reasons_carpenter or "")
            row.extend(item.checklist.get(t.field) for t in subtasks)
            grid.append(row)

    return grid


# --- site standards sheet (the project defaults the field app applies) --------


@dataclass(frozen=True)
class SiteStandardRow:
    """One type's project-level defaults, for the site sheet's second worksheet.

    Doors carry the standard tolerance deducted from a raw measurement and
    whether the type's rate card has the polish add-on; frames carry whether
    Standard Frame is enabled for the type and its standard wall width. The
    field app reads these so it can preview a door's deducted dimensions,
    pre-fill a standard frame's wall width, and show the polish coats only on
    the doors that are actually polished — all with no network.
    """

    type_code: str
    height_tolerance: float | None = None
    width_tolerance: float | None = None
    has_polish: bool = False
    standard_enabled: bool = False
    standard_wall_width: float | None = None


SITE_STANDARDS_TITLE = "Standards"

_STANDARDS_HEADER: dict[ItemKind, tuple[str, ...]] = {
    ItemKind.DOOR: ("Type", "Height Tolerance", "Width Tolerance", "Polish"),
    ItemKind.FRAME: ("Type", "Standard Frame", "Standard Wall Width"),
}


def build_site_standards_grid(kind: ItemKind, rows: list[SiteStandardRow]) -> list[list[object]]:
    """The site sheet's second worksheet: one row per type, its defaults.

    Read-only reference for the field app — nothing on this sheet is ever
    imported back, so a stale copy can never overwrite a project setting.
    """
    grid: list[list[object]] = [list(_STANDARDS_HEADER[kind])]
    for r in rows:
        if kind is ItemKind.DOOR:
            grid.append([
                r.type_code, r.height_tolerance, r.width_tolerance,
                "Yes" if r.has_polish else "No",
            ])
        else:
            grid.append([
                r.type_code,
                "Yes" if r.standard_enabled else "No",
                r.standard_wall_width,
            ])
    return grid
