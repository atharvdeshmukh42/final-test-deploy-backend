"""Store: a per-project material/consumable catalog, dispatch batches, and a
bill of materials used to give a rough estimate of remaining stock.

"Rough" is deliberate: the remaining-stock estimate trusts door/frame counts
that have reached Installed/Checked & Done, not an actual consumption log —
good enough to flag "you're about to run out", not an audited stock ledger.
"""

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.domain.catalog import TYPE_CODES_BY_KIND
from app.domain.enums import ItemKind, ItemStatus, ProjectStatus, ReviewStatus, Role, StoreItemKind
from app.models import (
    Door,
    Flat,
    Floor,
    Frame,
    Project,
    StoreDispatch,
    StoreDispatchLine,
    StoreDispatchReturn,
    StoreItem,
    StoreRequest,
    StoreRequestLine,
    StoreUtilizationLine,
    User,
)
from app.schemas.store import (
    DispatchCreate,
    DispatchLineRead,
    DispatchReturnEntry,
    DispatchRead,
    MaterialRequirementRow,
    MaterialRequirementSummary,
    StockRow,
    StoreItemCreate,
    StoreItemRead,
    StoreItemUpdate,
    StoreProjectSummary,
    StoreRequestCreate,
    StoreRequestLineRead,
    StoreRequestRead,
    StoreSummary,
    UtilizationCardRead,
    UtilizationEntryRead,
    UtilizationRowRead,
    UtilizationUpdate,
)

_INSTALLED_STATUSES = (ItemStatus.INSTALLED.value, ItemStatus.CHECKED_DONE.value)


# --- Catalog ------------------------------------------------------------------

def list_items(
    db: Session, project_id: int, kind: StoreItemKind | None = None, search: str | None = None
) -> list[StoreItemRead]:
    stmt = select(StoreItem).where(StoreItem.project_id == project_id).order_by(StoreItem.name)
    if kind is not None:
        stmt = stmt.where(StoreItem.kind == kind.value)
    if search:
        stmt = stmt.where(StoreItem.name.ilike(f"%{search}%"))
    return [StoreItemRead.model_validate(r) for r in db.scalars(stmt).all()]


def _load_item(db: Session, project_id: int, item_id: int) -> StoreItem:
    row = db.scalars(
        select(StoreItem).where(StoreItem.id == item_id, StoreItem.project_id == project_id)
    ).one_or_none()
    if row is None:
        raise NotFoundError("Store item not found.")
    return row


def create_item(db: Session, project_id: int, payload: StoreItemCreate) -> StoreItemRead:
    row = StoreItem(
        project_id=project_id,
        name=payload.name,
        specification=payload.specification,
        brand=payload.brand,
        kind=payload.kind.value,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return StoreItemRead.model_validate(row)


def update_item(
    db: Session, project_id: int, item_id: int, payload: StoreItemUpdate
) -> StoreItemRead:
    row = _load_item(db, project_id, item_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value.value if isinstance(value, StoreItemKind) else value)
    db.commit()
    db.refresh(row)
    return StoreItemRead.model_validate(row)


def set_item_image(
    db: Session, project_id: int, item_id: int, image_path: str | None
) -> StoreItemRead:
    row = _load_item(db, project_id, item_id)
    row.image_path = image_path
    db.commit()
    db.refresh(row)
    return StoreItemRead.model_validate(row)


def delete_item(db: Session, project_id: int, item_id: int) -> None:
    row = _load_item(db, project_id, item_id)
    dispatched = db.scalar(
        select(func.count())
        .select_from(StoreDispatchLine)
        .where(StoreDispatchLine.store_item_id == item_id)
    )
    if dispatched:
        raise ConflictError(
            f'Can\'t delete "{row.name}": it has already been dispatched on '
            f"{dispatched} occasion{'s' if dispatched != 1 else ''}."
        )
    used = db.scalar(
        select(func.count())
        .select_from(StoreUtilizationLine)
        .where(StoreUtilizationLine.store_item_id == item_id)
    )
    if used:
        raise ConflictError(
            f'Can\'t delete "{row.name}": it is used in {used} utilization '
            f"row{'s' if used != 1 else ''}. Remove it from those types first."
        )
    db.delete(row)
    db.commit()


# --- Dispatch -------------------------------------------------------------------

def _dispatch_read(d: StoreDispatch) -> DispatchRead:
    return DispatchRead(
        id=d.id,
        project_id=d.project_id,
        note=d.note,
        dispatched_by=d.dispatched_by,
        created_at=d.created_at,
        lines=[
            DispatchLineRead(
                id=line.id,
                store_item_id=line.store_item_id,
                item_name=line.item_name,
                item_kind=StoreItemKind(line.item_kind),
                quantity=line.quantity,
                returned_quantity=sum(r.quantity for r in line.returns),
            )
            for line in d.lines
        ],
    )


def list_dispatches(db: Session, project_id: int) -> list[DispatchRead]:
    rows = db.scalars(
        select(StoreDispatch)
        .where(StoreDispatch.project_id == project_id)
        .order_by(StoreDispatch.created_at.desc())
    ).all()
    return [_dispatch_read(d) for d in rows]


def _load_items_for_lines(db: Session, project_id: int, item_ids: set[int]) -> dict[int, StoreItem]:
    items = {
        i.id: i
        for i in db.scalars(
            select(StoreItem).where(
                StoreItem.id.in_(item_ids), StoreItem.project_id == project_id
            )
        ).all()
    }
    missing = item_ids - items.keys()
    if missing:
        raise NotFoundError(
            f"Store item(s) not found: {', '.join(str(i) for i in sorted(missing))}."
        )
    return items


def create_dispatch(
    db: Session, project_id: int, payload: DispatchCreate, actor: User
) -> DispatchRead:
    items = _load_items_for_lines(db, project_id, {line.store_item_id for line in payload.lines})
    dispatch = StoreDispatch(
        project_id=project_id,
        note=payload.note,
        dispatched_by=actor.full_name or actor.username,
        dispatched_by_id=actor.id,
    )
    for line in payload.lines:
        item = items[line.store_item_id]
        dispatch.lines.append(
            StoreDispatchLine(
                store_item_id=item.id,
                quantity=line.quantity,
                item_name=item.name,
                item_kind=item.kind,
            )
        )
    db.add(dispatch)
    db.commit()
    db.refresh(dispatch)
    return _dispatch_read(dispatch)


def _load_dispatch_line(
    db: Session, project_id: int, dispatch_id: int, line_id: int
) -> StoreDispatchLine:
    row = db.scalars(
        select(StoreDispatchLine)
        .join(StoreDispatch, StoreDispatchLine.dispatch_id == StoreDispatch.id)
        .where(
            StoreDispatchLine.id == line_id,
            StoreDispatchLine.dispatch_id == dispatch_id,
            StoreDispatch.project_id == project_id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Dispatch line not found.")
    return row


def return_dispatch_line(
    db: Session,
    project_id: int,
    dispatch_id: int,
    line_id: int,
    quantity: int,
    note: str | None,
    actor: User,
) -> DispatchRead:
    """Bring back some or all of what a dispatch line sent — the wrong item
    was dispatched, or too much of the right one. Never edits the original
    line; adds a StoreDispatchReturn instead, so the dispatch stays an honest
    record of what actually went out and the return is its own visible entry
    (transaction feed, stock estimate)."""
    line = _load_dispatch_line(db, project_id, dispatch_id, line_id)
    already_returned = sum(r.quantity for r in line.returns)
    remaining = line.quantity - already_returned
    if quantity > remaining:
        raise ConflictError(
            f'Can\'t return {quantity} of "{line.item_name}": only {remaining} of '
            f"{line.quantity} dispatched {'is' if remaining == 1 else 'are'} still outstanding."
        )
    line.returns.append(
        StoreDispatchReturn(
            quantity=quantity,
            note=note,
            returned_by_id=actor.id,
            returned_by_label=actor.full_name or actor.username,
        )
    )
    db.commit()
    db.refresh(line.dispatch)
    return _dispatch_read(line.dispatch)


def list_returns(db: Session, project_id: int) -> list[DispatchReturnEntry]:
    rows = db.scalars(
        select(StoreDispatchReturn)
        .join(StoreDispatchLine, StoreDispatchReturn.dispatch_line_id == StoreDispatchLine.id)
        .join(StoreDispatch, StoreDispatchLine.dispatch_id == StoreDispatch.id)
        .where(StoreDispatch.project_id == project_id)
        .order_by(StoreDispatchReturn.created_at.desc())
    ).all()
    return [
        DispatchReturnEntry(
            item_name=r.line.item_name,
            quantity=r.quantity,
            note=r.note,
            returned_by_label=r.returned_by_label,
            created_at=r.created_at,
        )
        for r in rows
    ]


# --- Utilization ----------------------------------------------------------------

def _distinct_types(db: Session, project_id: int, model: type, type_col) -> set[str]:
    rows = db.scalars(
        select(type_col)
        .join(Flat, model.flat_id == Flat.id)
        .join(Floor, Flat.floor_id == Floor.id)
        .where(Floor.project_id == project_id, type_col.is_not(None))
        .distinct()
    ).all()
    return {code for code in rows if code}


def _ordered(codes: set[str], kind: ItemKind) -> list[str]:
    catalog = TYPE_CODES_BY_KIND[kind]
    in_catalog = [c for c in catalog if c in codes]
    extras = sorted(c for c in codes if c not in catalog)
    return in_catalog + extras


def read_utilization(db: Session, project_id: int) -> UtilizationCardRead:
    lines = db.scalars(
        select(StoreUtilizationLine).where(StoreUtilizationLine.project_id == project_id)
    ).all()
    item_ids = {line.store_item_id for line in lines}
    items = (
        {i.id: i for i in db.scalars(select(StoreItem).where(StoreItem.id.in_(item_ids))).all()}
        if item_ids
        else {}
    )

    by_type: dict[tuple[ItemKind, str], list[StoreUtilizationLine]] = defaultdict(list)
    for line in lines:
        by_type[(ItemKind(line.item_kind), line.type_code)].append(line)

    present = {
        ItemKind.DOOR: _distinct_types(db, project_id, Door, Door.door_type),
        ItemKind.FRAME: _distinct_types(db, project_id, Frame, Frame.frame_type),
    }

    rows: list[UtilizationRowRead] = []
    for kind in (ItemKind.DOOR, ItemKind.FRAME):
        codes = set(present.get(kind, set())) | {code for (k, code) in by_type if k is kind}
        for code in _ordered(codes, kind):
            entries = [
                UtilizationEntryRead(
                    store_item_id=line.store_item_id,
                    item_name=items[line.store_item_id].name
                    if line.store_item_id in items
                    else "",
                    qty_per_unit=line.qty_per_unit,
                )
                for line in by_type.get((kind, code), [])
            ]
            rows.append(UtilizationRowRead(item_kind=kind, type_code=code, entries=entries))

    materials = db.scalars(
        select(StoreItem)
        .where(StoreItem.project_id == project_id, StoreItem.kind == StoreItemKind.MATERIAL.value)
        .order_by(StoreItem.name)
    ).all()
    return UtilizationCardRead(
        project_id=project_id,
        rows=rows,
        materials=[StoreItemRead.model_validate(m) for m in materials],
    )


def update_utilization(
    db: Session, project_id: int, payload: UtilizationUpdate
) -> UtilizationCardRead:
    wanted_ids = {u.store_item_id for u in payload.lines if u.qty_per_unit > 0}
    if wanted_ids:
        owned_ids = set(
            db.scalars(
                select(StoreItem.id).where(
                    StoreItem.id.in_(wanted_ids), StoreItem.project_id == project_id
                )
            ).all()
        )
        missing = wanted_ids - owned_ids
        if missing:
            raise NotFoundError(
                f"Store item(s) not found: {', '.join(str(i) for i in sorted(missing))}."
            )

    existing = {
        (ItemKind(r.item_kind), r.type_code, r.store_item_id): r
        for r in db.scalars(
            select(StoreUtilizationLine).where(StoreUtilizationLine.project_id == project_id)
        )
    }
    for update in payload.lines:
        key = (update.item_kind, update.type_code, update.store_item_id)
        row = existing.get(key)
        if update.qty_per_unit == 0:
            if row is not None:
                db.delete(row)
            continue
        if row is not None:
            row.qty_per_unit = update.qty_per_unit
        else:
            db.add(
                StoreUtilizationLine(
                    project_id=project_id,
                    item_kind=update.item_kind.value,
                    type_code=update.type_code,
                    store_item_id=update.store_item_id,
                    qty_per_unit=update.qty_per_unit,
                )
            )
    db.commit()
    return read_utilization(db, project_id)


# --- Stock summary (rough estimation) --------------------------------------

def _type_counts(
    db: Session, project_id: int, statuses: tuple[str, ...] | None
) -> dict[tuple[ItemKind, str], int]:
    """Doors/frames by type, optionally restricted to a set of statuses.

    `statuses=None` counts every door/frame regardless of status — the full
    bill-of-materials basis for "how much will this project need in total".
    Passing `_INSTALLED_STATUSES` instead narrows to units whose install work
    is actually done, for the rough remaining-stock-at-site estimate."""
    counts: dict[tuple[ItemKind, str], int] = {}
    door_stmt = (
        select(Door.door_type, func.sum(func.coalesce(Door.qty, 1)))
        .join(Flat, Door.flat_id == Flat.id)
        .join(Floor, Flat.floor_id == Floor.id)
        .where(Floor.project_id == project_id, Door.door_type.is_not(None))
        .group_by(Door.door_type)
    )
    if statuses is not None:
        door_stmt = door_stmt.where(Door.status.in_(statuses))
    for type_code, qty in db.execute(door_stmt).all():
        counts[(ItemKind.DOOR, type_code)] = int(qty or 0)

    frame_stmt = (
        select(Frame.frame_type, func.sum(func.coalesce(Frame.qty, 1)))
        .join(Flat, Frame.flat_id == Flat.id)
        .join(Floor, Flat.floor_id == Floor.id)
        .where(Floor.project_id == project_id, Frame.frame_type.is_not(None))
        .group_by(Frame.frame_type)
    )
    if statuses is not None:
        frame_stmt = frame_stmt.where(Frame.status.in_(statuses))
    for type_code, qty in db.execute(frame_stmt).all():
        counts[(ItemKind.FRAME, type_code)] = int(qty or 0)
    return counts


def _dispatched_quantities(
    dispatches: list[DispatchRead],
) -> tuple[dict[int, int], dict[int, tuple[str, StoreItemKind]]]:
    """Net dispatched-minus-returned quantity per item, plus a name/kind
    snapshot — shared by the stock estimate and the material requirement."""
    dispatched_qty: dict[int, int] = defaultdict(int)
    item_meta: dict[int, tuple[str, StoreItemKind]] = {}
    for d in dispatches:
        for line in d.lines:
            dispatched_qty[line.store_item_id] += line.quantity - line.returned_quantity
            item_meta[line.store_item_id] = (line.item_name, line.item_kind)
    return dispatched_qty, item_meta


def stock_summary(db: Session, project_id: int) -> StoreSummary:
    dispatches = list_dispatches(db, project_id)
    dispatched_qty, item_meta = _dispatched_quantities(dispatches)

    util_lines = db.scalars(
        select(StoreUtilizationLine).where(StoreUtilizationLine.project_id == project_id)
    ).all()
    counts = _type_counts(db, project_id, _INSTALLED_STATUSES)
    estimated_used: dict[int, int] = defaultdict(int)
    for line in util_lines:
        n = counts.get((ItemKind(line.item_kind), line.type_code), 0)
        estimated_used[line.store_item_id] += n * line.qty_per_unit

    all_ids = set(dispatched_qty) | set(estimated_used)
    catalog = (
        {i.id: i for i in db.scalars(select(StoreItem).where(StoreItem.id.in_(all_ids))).all()}
        if all_ids
        else {}
    )

    def sort_key(item_id: int) -> str:
        name = item_meta.get(item_id, (None, None))[0] or catalog[item_id].name
        return name.lower()

    stock: list[StockRow] = []
    total_est = 0
    total_rem = 0
    for item_id in sorted(all_ids, key=sort_key):
        cat = catalog.get(item_id)
        fallback_kind = StoreItemKind(cat.kind) if cat else StoreItemKind.MATERIAL
        name, kind = item_meta.get(item_id, (cat.name if cat else "", fallback_kind))
        tracked = kind is StoreItemKind.MATERIAL
        used = estimated_used.get(item_id, 0) if tracked else None
        dispatched = dispatched_qty.get(item_id, 0)
        remaining = (dispatched - used) if tracked and used is not None else None
        if tracked:
            total_est += used or 0
            total_rem += remaining or 0
        stock.append(
            StockRow(
                store_item_id=item_id,
                item_name=name,
                brand=cat.brand if cat else None,
                kind=kind,
                dispatched_qty=dispatched,
                estimated_used_qty=used,
                remaining_qty=remaining,
            )
        )

    return StoreSummary(
        project_id=project_id,
        total_dispatched=sum(dispatched_qty.values()),
        total_estimated_used=total_est,
        total_remaining=total_rem,
        stock=stock,
        dispatches=dispatches,
    )


def material_requirement(db: Session, project_id: int) -> MaterialRequirementSummary:
    """How much of each tracked material the whole project will need once
    every door/frame is done, versus how much has actually been sent —
    unlike `stock_summary`'s installed-only estimate, this counts every
    door/frame regardless of status, so it answers "what's still left to
    send from HQ", not "what's likely sitting at site right now"."""
    dispatched_qty, item_meta = _dispatched_quantities(list_dispatches(db, project_id))

    util_lines = db.scalars(
        select(StoreUtilizationLine).where(StoreUtilizationLine.project_id == project_id)
    ).all()
    counts = _type_counts(db, project_id, None)
    required: dict[int, int] = defaultdict(int)
    for line in util_lines:
        n = counts.get((ItemKind(line.item_kind), line.type_code), 0)
        required[line.store_item_id] += n * line.qty_per_unit

    material_ids = {
        item_id for item_id, (_, kind) in item_meta.items() if kind is StoreItemKind.MATERIAL
    }
    all_ids = set(required) | material_ids
    catalog = (
        {i.id: i for i in db.scalars(select(StoreItem).where(StoreItem.id.in_(all_ids))).all()}
        if all_ids
        else {}
    )

    def sort_key(item_id: int) -> str:
        name = item_meta.get(item_id, (None, None))[0] or catalog[item_id].name
        return name.lower()

    rows: list[MaterialRequirementRow] = []
    for item_id in sorted(all_ids, key=sort_key):
        cat = catalog.get(item_id)
        name = item_meta.get(item_id, (cat.name if cat else "", None))[0]
        req = required.get(item_id, 0)
        dispatched = dispatched_qty.get(item_id, 0)
        rows.append(
            MaterialRequirementRow(
                store_item_id=item_id,
                item_name=name,
                brand=cat.brand if cat else None,
                required_qty=req,
                dispatched_qty=dispatched,
                pending_qty=req - dispatched,
            )
        )

    return MaterialRequirementSummary(
        project_id=project_id,
        total_required=sum(r.required_qty for r in rows),
        total_dispatched=sum(r.dispatched_qty for r in rows),
        total_pending=sum(r.pending_qty for r in rows),
        rows=rows,
    )


# --- material requests (site-staff requests, store dispatches) ----------------


def _request_read(r: StoreRequest) -> StoreRequestRead:
    return StoreRequestRead(
        id=r.id,
        project_id=r.project_id,
        note=r.note,
        status=ReviewStatus(r.status),
        requested_by_label=r.requested_by_label,
        reviewed_by_label=r.reviewed_by_label,
        reviewed_at=r.reviewed_at,
        review_note=r.review_note,
        dispatch_id=r.dispatch_id,
        created_at=r.created_at,
        lines=[
            StoreRequestLineRead(
                store_item_id=line.store_item_id,
                item_name=line.item_name,
                item_kind=StoreItemKind(line.item_kind),
                quantity=line.quantity,
            )
            for line in r.lines
        ],
    )


def list_requests(db: Session, project_id: int) -> list[StoreRequestRead]:
    rows = db.scalars(
        select(StoreRequest)
        .where(StoreRequest.project_id == project_id)
        .order_by(StoreRequest.created_at.desc())
    ).all()
    return [_request_read(r) for r in rows]


def create_request(
    db: Session, project_id: int, payload: StoreRequestCreate, actor: User
) -> StoreRequestRead:
    items = _load_items_for_lines(db, project_id, {line.store_item_id for line in payload.lines})
    request = StoreRequest(
        project_id=project_id,
        note=payload.note,
        status=ReviewStatus.PENDING.value,
        requested_by_id=actor.id,
        requested_by_label=actor.full_name or actor.username,
    )
    for line in payload.lines:
        item = items[line.store_item_id]
        request.lines.append(
            StoreRequestLine(
                store_item_id=item.id,
                quantity=line.quantity,
                item_name=item.name,
                item_kind=item.kind,
            )
        )
    db.add(request)
    db.commit()
    db.refresh(request)
    return _request_read(request)


def _load_request(db: Session, project_id: int, request_id: int) -> StoreRequest:
    row = db.scalars(
        select(StoreRequest).where(
            StoreRequest.id == request_id, StoreRequest.project_id == project_id
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Material request not found.")
    return row


def review_request(
    db: Session, project_id: int, request_id: int, decision: str, note: str | None, actor: User
) -> StoreRequestRead:
    """Accepting dispatches exactly the requested lines — the same
    StoreDispatch a direct dispatch would create, linked back via
    dispatch_id. Rejecting leaves no dispatch; the site-staff member can
    resubmit with a note explaining why, same as a rejected expense."""
    request = _load_request(db, project_id, request_id)
    if request.status != ReviewStatus.PENDING.value:
        raise ConflictError("This request has already been reviewed.")

    if decision == ReviewStatus.ACCEPTED.value:
        dispatch = StoreDispatch(
            project_id=project_id,
            note=request.note,
            dispatched_by=actor.full_name or actor.username,
            dispatched_by_id=actor.id,
        )
        for line in request.lines:
            dispatch.lines.append(
                StoreDispatchLine(
                    store_item_id=line.store_item_id,
                    quantity=line.quantity,
                    item_name=line.item_name,
                    item_kind=line.item_kind,
                )
            )
        db.add(dispatch)
        db.flush()
        request.dispatch_id = dispatch.id

    request.status = decision
    request.reviewed_by_id = actor.id
    request.reviewed_by_label = actor.full_name or actor.username
    request.reviewed_at = datetime.now(UTC)
    request.review_note = note
    db.commit()
    db.refresh(request)
    return _request_read(request)


def all_projects_summary(db: Session) -> list[StoreProjectSummary]:
    """One row per active project, for the Store landing page: how many
    material requests are waiting, and when this project last saw a dispatch.
    Completed projects don't clutter this queue."""
    pending_counts = dict(
        db.execute(
            select(StoreRequest.project_id, func.count())
            .where(StoreRequest.status == ReviewStatus.PENDING.value)
            .group_by(StoreRequest.project_id)
        ).all()
    )
    last_dispatch = dict(
        db.execute(
            select(StoreDispatch.project_id, func.max(StoreDispatch.created_at))
            .group_by(StoreDispatch.project_id)
        ).all()
    )
    projects = db.scalars(
        select(Project).where(Project.status == ProjectStatus.ACTIVE.value).order_by(Project.id)
    ).all()
    return [
        StoreProjectSummary(
            project_id=p.id,
            project_name=p.name,
            pending_request_count=pending_counts.get(p.id, 0),
            last_dispatch_at=last_dispatch.get(p.id),
        )
        for p in projects
    ]


def delete_request(db: Session, project_id: int, request_id: int, actor: User) -> None:
    """Admin/supervisor/store may remove any request; the requester may
    cancel their own while it's still pending."""
    request = _load_request(db, project_id, request_id)
    is_manager = actor.role in (Role.ADMIN, Role.SUPERVISOR, Role.STORE)
    is_own_pending = (
        request.requested_by_id == actor.id and request.status == ReviewStatus.PENDING.value
    )
    if not is_manager and not is_own_pending:
        raise PermissionDeniedError()
    db.delete(request)
    db.commit()
