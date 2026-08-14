import re
from datetime import datetime

from pydantic import EmailStr, Field, field_validator

from app.schemas.common import ORMModel, StrictModel

_PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_GST_RE = re.compile(r"^[0-9A-Z]{15}$")


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def mask_tail(value: str | None, visible: int = 4) -> str | None:
    """Show only the last `visible` characters; the rest become bullets.

    Used so KYC identifiers are never shown in full in list views, only in the
    single-contractor detail where they are edited.
    """
    if not value:
        return value
    if len(value) <= visible:
        return "•" * len(value)
    return "•" * (len(value) - visible) + value[-visible:]


class _ContractorFields(StrictModel):
    company: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    location: str | None = Field(default=None, max_length=255)
    gst_number: str | None = Field(default=None, max_length=32)
    aadhaar_number: str | None = Field(default=None, max_length=20)
    pan_number: str | None = Field(default=None, max_length=16)

    @field_validator("company", "phone", "location", mode="before")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _clean(v)

    @field_validator("gst_number")
    @classmethod
    def _gst(cls, v: str | None) -> str | None:
        v = _clean(v)
        if v is None:
            return None
        v = v.upper()
        if not _GST_RE.match(v):
            raise ValueError("GST number must be 15 letters/digits.")
        return v

    @field_validator("aadhaar_number")
    @classmethod
    def _aadhaar(cls, v: str | None) -> str | None:
        v = _clean(v)
        if v is None:
            return None
        digits = re.sub(r"[\s-]", "", v)
        if not (digits.isdigit() and len(digits) == 12):
            raise ValueError("Aadhaar number must be 12 digits.")
        return digits

    @field_validator("pan_number")
    @classmethod
    def _pan(cls, v: str | None) -> str | None:
        v = _clean(v)
        if v is None:
            return None
        v = v.upper()
        if not _PAN_RE.match(v):
            raise ValueError("PAN must look like ABCDE1234F.")
        return v


class ContractorCreate(_ContractorFields):
    name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required.")
        return v


class ContractorUpdate(_ContractorFields):
    # Every field optional so a caller can patch one thing; name still can't be blanked.
    name: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("Name cannot be empty.")
        return v


class ContractorRead(ORMModel):
    """Full record, including unmasked KYC — supervisor+admin, single-record only."""

    id: int
    name: str
    company: str | None
    phone: str | None
    email: str | None
    location: str | None
    gst_number: str | None
    aadhaar_number: str | None
    pan_number: str | None
    created_at: datetime
    updated_at: datetime | None


class ContractorListItem(StrictModel):
    """List row: KYC masked, plus a live payout roll-up."""

    id: int
    name: str
    company: str | None
    phone: str | None
    email: str | None
    location: str | None
    gst_number: str | None
    aadhaar_number: str | None
    pan_number: str | None
    project_count: int
    payout_total_paise: int


def to_list_item(
    contractor: object, *, project_count: int, payout_total_paise: int
) -> ContractorListItem:
    g = contractor.__dict__.get
    return ContractorListItem(
        id=g("id"),
        name=g("name"),
        company=g("company"),
        phone=g("phone"),
        email=g("email"),
        location=g("location"),
        gst_number=mask_tail(g("gst_number")),
        aadhaar_number=mask_tail(g("aadhaar_number")),
        pan_number=mask_tail(g("pan_number")),
        project_count=project_count,
        payout_total_paise=payout_total_paise,
    )
