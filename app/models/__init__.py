"""Importing every model here keeps SQLAlchemy's registry complete.

Relationships reference each other by string name, so a partially-imported
package leaves those names unresolvable at mapper-configuration time.
"""

from app.models.contractor import (
    Contractor,
    ContractorHandover,
    ContractorPayment,
    ItemEarningCredit,
    ProjectRate,
    ProjectStandardFrame,
    ProjectTolerance,
)
from app.models.event import ItemEvent
from app.models.expense import ProjectExpense
from app.models.item import Door, Frame
from app.models.mortise_lock import MortiseLockType
from app.models.project import Flat, Floor, Project
from app.models.project_access import ProjectStaffAccess, RoleAccessDefault
from app.models.replacement import ItemReplacement
from app.models.specification import (
    ProjectContact,
    ProjectDoorSpec,
    ProjectFrameSpec,
)
from app.models.store import (
    StoreDispatch,
    StoreDispatchLine,
    StoreDispatchReturn,
    StoreItem,
    StoreRequest,
    StoreRequestLine,
    StoreUtilizationLine,
)
from app.models.user import RefreshToken, User, project_staff

__all__ = [
    "Contractor",
    "ContractorHandover",
    "ContractorPayment",
    "Door",
    "Flat",
    "Floor",
    "Frame",
    "ItemEarningCredit",
    "ItemEvent",
    "ItemReplacement",
    "MortiseLockType",
    "Project",
    "ProjectContact",
    "ProjectDoorSpec",
    "ProjectExpense",
    "ProjectFrameSpec",
    "ProjectRate",
    "ProjectStaffAccess",
    "ProjectStandardFrame",
    "ProjectTolerance",
    "RefreshToken",
    "RoleAccessDefault",
    "StoreDispatch",
    "StoreDispatchLine",
    "StoreDispatchReturn",
    "StoreItem",
    "StoreRequest",
    "StoreRequestLine",
    "StoreUtilizationLine",
    "User",
    "project_staff",
]
