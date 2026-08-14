"""Advancing measured items into the installation phase.

The prototype duplicated this rule at two nesting depths (per-flat and
per-project). It lives once here and both endpoints walk to the same helper.
"""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError
from app.domain.assignment import holder_of
from app.domain.enums import ItemStatus, Phase
from app.domain.installation import is_measured, is_replacement_pending
from app.models import Flat, Floor, Project


def is_ready_for_production(item: Any) -> bool:
    return (
        item.phase == Phase.MEASUREMENT
        and not item.pending_reasons_builder
        and not item.pending_reasons_carpenter
        and is_measured(item)
    )


def _advance(items: Iterable[Any]) -> int:
    advanced = 0
    for item in items:
        if is_ready_for_production(item):
            item.phase = Phase.INSTALLATION
            item.status = ItemStatus.PENDING
            advanced += 1
    return advanced


def _advance_flat(flat: Flat) -> int:
    return _advance(flat.doors) + _advance(flat.frames)


def project_id_of_flat(db: Session, flat_id: int) -> int | None:
    """Resolve a flat's project id, for the per-project access check before
    `send_flat_to_production` runs."""
    return db.scalar(
        select(Floor.project_id).join(Flat, Flat.floor_id == Floor.id).where(Flat.id == flat_id)
    )


def send_flat_to_production(db: Session, flat_id: int) -> int:
    flat = db.scalars(
        select(Flat)
        .where(Flat.id == flat_id)
        .options(selectinload(Flat.doors), selectinload(Flat.frames))
    ).one_or_none()
    if flat is None:
        raise NotFoundError("Flat not found.")

    count = _advance_flat(flat)
    db.commit()
    return count


def send_project_to_production(db: Session, project_id: int) -> int:
    project = db.scalars(
        select(Project)
        .where(Project.id == project_id)
        .options(
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.doors),
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.frames),
        )
    ).one_or_none()
    if project is None:
        raise NotFoundError("Project not found.")

    count = sum(_advance_flat(flat) for floor in project.floors for flat in floor.flats)
    db.commit()
    return count


def release_retention(db: Session, project_id: int, contractor_id: int | None = None) -> int:
    """Release the retention (balance after 6 month) for a project's handed-over
    items: set `balance_6m`, moving that payout weight from retained into earned.
    Only items whose handover is done are eligible — and never one with an open
    replacement, even if handover happened before the damage was reported (e.g.
    damage found inside the retention window itself).

    With `contractor_id`, only the items that contractor currently holds are
    released. Retention is settled per contractor, so one of them reaching the
    end of their floors must not release everybody else's holdback."""
    project = db.scalars(
        select(Project)
        .where(Project.id == project_id)
        .options(
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.doors),
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.frames),
        )
    ).one_or_none()
    if project is None:
        raise NotFoundError("Project not found.")

    released = 0
    for floor in project.floors:
        for flat in floor.flats:
            if contractor_id is not None and (
                holder_of(flat.contractor_id, floor.contractor_id, project.contractor_id)
                != contractor_id
            ):
                continue
            for item in (*flat.doors, *flat.frames):
                if (
                    getattr(item, "checking_handover", False)
                    and not getattr(item, "balance_6m", False)
                    and not is_replacement_pending(item)
                ):
                    item.balance_6m = True
                    released += 1
    db.commit()
    return released
