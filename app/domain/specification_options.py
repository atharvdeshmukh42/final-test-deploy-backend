"""Dropdown option lists for the project door/frame order specification form.

Sourced from the two paper order forms this feature digitizes: the bilingual
Door/Frame Order Checklist (which enumerates clean option lists for most
fields) and the DOOR FORMAT sheet (wood/grade/lipping/freight options).
Advisory only, same spirit as `catalog.py` — the API accepts any string,
these just drive the form's `<select>` options.
"""

DOOR_WOOD_OPTIONS: tuple[str, ...] = (
    "Pine", "Devdar", "Hard Wood (HW)", "MR", "BWR", "BWP",
    "Sagvan", "BWP (Black)", "Single Core", "Double Core",
)

DOOR_GRADE_OPTIONS: tuple[str, ...] = ("BWR", "BWP")

YES_NO_OPTIONS: tuple[str, ...] = ("Yes", "No")

DOOR_DESIGN_OPTIONS: tuple[str, ...] = ("Plain", "Design / Groove")

DOOR_TYPE_OPTIONS: tuple[str, ...] = ("Normal", "Postforming", "Edge Binding")

# Frame's "wall to wall vs standard" style — the same choice appears
# unlabeled-but-enumerated on the door checklist's "Door Frame" field.
FRAME_STYLE_OPTIONS: tuple[str, ...] = ("Wall to Wall", "Standard")

RUBBER_SEAL_OPTIONS: tuple[str, ...] = ("Included", "Not Included")

FREIGHT_BY_OPTIONS: tuple[str, ...] = ("Party", "Company")
