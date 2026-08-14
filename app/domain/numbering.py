"""Flat/floor numbering convention.

A flat number encodes its floor as everything except the last two digits:
"101" -> floor "1", "2205" -> floor "22". Numbers shorter than three digits
belong to floor "1". This was an unexplained string slice in the old importer.
"""


class InvalidFlatNumberError(ValueError):
    pass


def normalise_flat_number(raw: object) -> str:
    """Coerce a spreadsheet cell into a canonical flat number string."""
    if raw is None:
        raise InvalidFlatNumberError("Flat number is empty")
    if isinstance(raw, bool):
        raise InvalidFlatNumberError(f"Flat number is not numeric: {raw!r}")
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, float):
        if raw != int(raw):
            raise InvalidFlatNumberError(f"Flat number is not a whole number: {raw!r}")
        value = int(raw)
    else:
        text = str(raw).strip()
        if not text:
            raise InvalidFlatNumberError("Flat number is empty")
        try:
            value = int(float(text))
        except ValueError as exc:
            raise InvalidFlatNumberError(f"Flat number is not numeric: {raw!r}") from exc
    if value <= 0:
        raise InvalidFlatNumberError(f"Flat number must be positive: {raw!r}")
    return str(value)


def floor_from_flat(flat_number: str) -> str:
    if not flat_number.isdigit():
        raise InvalidFlatNumberError(f"Flat number is not numeric: {flat_number!r}")
    return flat_number[:-2] if len(flat_number) >= 3 else "1"
