"""Imports every model so Alembic's autogenerate sees the full metadata."""

from app.db.base_class import Base
from app.models.contractor import (
    Contractor,
    ContractorPayment,
    ProjectRate,
    ProjectTolerance,
)
from app.models.item import Door, Frame
from app.models.project import Flat, Floor, Project
from app.models.user import RefreshToken, User

__all__ = [
    "Base",
    "Contractor",
    "ContractorPayment",
    "Door",
    "Flat",
    "Floor",
    "Frame",
    "Project",
    "ProjectRate",
    "ProjectTolerance",
    "RefreshToken",
    "User",
]
