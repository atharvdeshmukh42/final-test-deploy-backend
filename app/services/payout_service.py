"""Compute contractor payouts. Always live from current data, never stored.

A project can be split between several contractors (by floor, by flat, or
both), so every item is priced under *its own holder's* rate card and the
totals are reported per contractor as well as per project. Where work has
changed hands part-way through, the outgoing contractor's share is already
frozen as an ItemEarningCredit and is subtracted from what the new holder
earns — see domain.assignment for the arithmetic and why.
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.domain.assignment import ItemHolding, holder_of, project_earnings
from app.domain.enums import ItemKind, ProjectStatus, ReviewStatus
from app.domain.installation import (
    DOOR_SUBTASKS,
    HANDOVER_FIELD,
    POLISH_SUBTASKS,
    SUBTASKS_BY_KIND,
    mortise_progress_pct,
    polish_progress_pct,
    progress_pct,
)
from app.domain.payout import (
    DoorAddon,
    TypeBreakdown,
    compute_project_payout,
    door_addon_earning,
)
from app.models import (
    Contractor,
    Flat,
    Floor,
    ItemEarningCredit,
    Project,
    ProjectExpense,
)
from app.schemas.payment import ContractorPaymentRead
from app.schemas.payout import (
    AccountsProjectSummary,
    ContractorPaymentSection,
    ContractorPayoutRead,
    ContractorProjectPayout,
    FittingStatus,
    ItemPayoutRow,
    PayoutLine,
    ProjectPaymentView,
    ProjectPayoutRead,
    RevenueStream,
    UnpricedAddon,
    UnratedType,
)
from app.services import assignment_service, payment_service, rate_service
from app.services.rate_service import RateBook

# Handover/retention are shared across every stream (one physical door, one
# handover moment); each stream just reuses these two entries alongside its
# own fitting step(s).
_SHARED_TAIL: tuple[tuple[str, str, bool], ...] = (
    (HANDOVER_FIELD, "Checking & Handover", False),
    ("balance_6m", "Balance After 6 Month", True),
)


@dataclass(frozen=True)
class ItemContext:
    """One door/frame with everything needed to price and place it: where it
    sits, and which contractor is on the hook for it right now."""

    item: object
    kind: ItemKind
    floor_number: str | None
    flat_number: str | None
    contractor_id: int | None

    @property
    def type_code(self) -> str:
        attr = "door_type" if self.kind is ItemKind.DOOR else "frame_type"
        return getattr(self.item, attr, None) or ""


def _load_project(db: Session, project_id: int) -> Project | None:
    return db.scalars(
        select(Project)
        .where(Project.id == project_id)
        .options(
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.doors),
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.frames),
        )
    ).one_or_none()


def _contexts(project: Project | None) -> list[ItemContext]:
    """Every item in the project, each tagged with its resolved contractor."""
    if project is None:
        return []
    contexts: list[ItemContext] = []
    for floor in project.floors:
        for flat in floor.flats:
            contractor_id = holder_of(
                flat.contractor_id, floor.contractor_id, project.contractor_id
            )
            for item, kind in (
                *((d, ItemKind.DOOR) for d in flat.doors),
                *((f, ItemKind.FRAME) for f in flat.frames),
            ):
                contexts.append(
                    ItemContext(
                        item=item,
                        kind=kind,
                        floor_number=floor.floor_number,
                        flat_number=flat.flat_number,
                        contractor_id=contractor_id,
                    )
                )
    return contexts


def credits_by_item(db: Session, project_id: int) -> dict[tuple[str, int], int]:
    """(item_kind, item_id) -> total paise already frozen to past holders."""
    rows = db.execute(
        select(
            ItemEarningCredit.item_kind,
            ItemEarningCredit.item_id,
            func.sum(ItemEarningCredit.earned_paise),
        )
        .where(ItemEarningCredit.project_id == project_id)
        .group_by(ItemEarningCredit.item_kind, ItemEarningCredit.item_id)
    ).all()
    return {(kind, item_id): total or 0 for kind, item_id, total in rows}


class Pricer:
    """Prices items under whichever contractor holds them, caching each
    contractor's resolved add-on map so a project-wide sweep stays at one pass.

    Public because assignment_service prices the same way when it freezes a
    handover — the frozen figure has to be the one the payment page showed a
    moment earlier, so both sides must go through this.
    """

    def __init__(self, book: RateBook):
        self.book = book
        self._addons: dict[int | None, dict[str, DoorAddon]] = {}

    def addons(self, contractor_id: int | None) -> dict[str, DoorAddon]:
        if contractor_id not in self._addons:
            self._addons[contractor_id] = self.book.door_addons(contractor_id)
        return self._addons[contractor_id]

    def rate(self, ctx: ItemContext) -> int | None:
        return self.book.price(ctx.kind, ctx.type_code, ctx.contractor_id)

    def addon(self, ctx: ItemContext) -> DoorAddon | None:
        if ctx.kind is not ItemKind.DOOR:
            return None
        return self.addons(ctx.contractor_id).get(ctx.type_code)

    def earned(self, ctx: ItemContext) -> int:
        """This item's full live value under its holder's card: base plus both
        add-on streams."""
        rate = self.rate(ctx)
        pct = progress_pct(ctx.item, ctx.kind)
        base = 0 if rate is None else (rate * pct) // 100
        mortise, polish = door_addon_earning(ctx.item, self.addon(ctx))
        return base + mortise + polish

    def expected(self, ctx: ItemContext) -> int | None:
        """The same at 100% — the contract value of this one item."""
        rate = self.rate(ctx)
        addon = self.addon(ctx)
        if rate is None and addon is None:
            return None
        total = rate or 0
        if addon:
            total += (addon.mortise_price_paise or 0) + (addon.polish_price_paise or 0)
        return total if (rate is not None or total) else None


def _holdings(
    contexts: list[ItemContext], pricer: Pricer, credited: dict[tuple[str, int], int]
) -> list[ItemHolding]:
    return [
        ItemHolding(
            item_kind=ctx.kind,
            item_id=ctx.item.id,
            contractor_id=ctx.contractor_id,
            live_earned_paise=pricer.earned(ctx),
            credited_paise=credited.get((ctx.kind.value, ctx.item.id), 0),
        )
        for ctx in contexts
    ]


def project_earnings_split(db: Session, project_id: int):
    """Who has earned what on this project, credits and all.

    The settlement number — what each contractor is actually owed — as opposed
    to `project_payout`, which values the rate card gross of any handover.
    """
    project = _load_project(db, project_id)
    contexts = _contexts(project)
    pricer = Pricer(rate_service.rate_book(db, project_id))
    holdings = _holdings(contexts, pricer, credits_by_item(db, project_id))
    credits = [
        (row.contractor_id, row.earned_paise)
        for row in db.scalars(
            select(ItemEarningCredit).where(ItemEarningCredit.project_id == project_id)
        )
    ]
    return project_earnings(holdings, credits)


def _merge_lines(grouped: list[list[TypeBreakdown]]) -> list[TypeBreakdown]:
    """Fold each contractor's per-type breakdown into one project-wide list.

    `rate_paise` survives only where every contributor agrees on it — with two
    contractors on different rates for the same type there is no single number
    to show, and inventing one (a first-wins, or an average) would misreport
    the card. None reads as "mixed" in the UI.
    """
    merged: dict[tuple[ItemKind, str], TypeBreakdown] = {}
    mixed: set[tuple[ItemKind, str]] = set()
    for lines in grouped:
        for line in lines:
            key = (line.kind, line.type_code)
            current = merged.get(key)
            if current is None:
                merged[key] = line
                continue
            if current.rate_paise != line.rate_paise:
                mixed.add(key)
            merged[key] = TypeBreakdown(
                kind=line.kind,
                type_code=line.type_code,
                item_count=current.item_count + line.item_count,
                rate_paise=current.rate_paise,
                earned_paise=current.earned_paise + line.earned_paise,
                mortise_earned_paise=current.mortise_earned_paise + line.mortise_earned_paise,
                polish_earned_paise=current.polish_earned_paise + line.polish_earned_paise,
            )
    for key in mixed:
        line = merged[key]
        merged[key] = TypeBreakdown(
            kind=line.kind,
            type_code=line.type_code,
            item_count=line.item_count,
            rate_paise=None,
            earned_paise=line.earned_paise,
            mortise_earned_paise=line.mortise_earned_paise,
            polish_earned_paise=line.polish_earned_paise,
        )
    return [merged[key] for key in sorted(merged, key=lambda k: (k[0].value, k[1]))]


def project_payout(
    db: Session, project_id: int, contractor_id: int | None = None
) -> ProjectPayoutRead:
    """The rate card valued at today's progress, by type.

    Gross: this is what the work is worth, not how it is split after a
    handover — see `project_earnings_split` for the settlement view. With no
    `contractor_id` every item is included, each priced under its own holder's
    card; with one, only that contractor's items.
    """
    book = rate_service.rate_book(db, project_id)
    contexts = _contexts(_load_project(db, project_id))
    if contractor_id is not None:
        contexts = [c for c in contexts if c.contractor_id == contractor_id]

    by_holder: dict[int | None, list[ItemContext]] = {}
    for ctx in contexts:
        by_holder.setdefault(ctx.contractor_id, []).append(ctx)

    grouped_lines: list[list[TypeBreakdown]] = []
    unrated: dict[tuple[ItemKind, str], UnratedType] = {}
    unpriced: dict[str, UnpricedAddon] = {}
    total = 0
    for holder, holder_contexts in by_holder.items():
        payout = compute_project_payout(
            [(ctx.item, ctx.kind) for ctx in holder_contexts],
            book.rates_map(holder),
            book.door_addons(holder),
        )
        total += payout.total_paise
        grouped_lines.append(payout.lines)
        for entry in payout.unrated:
            unrated[(entry.kind, entry.type_code)] = UnratedType(
                item_kind=entry.kind, type_code=entry.type_code
            )
        for addon in payout.unpriced_addons:
            unpriced[addon.type_code] = UnpricedAddon(
                type_code=addon.type_code,
                missing_polish_price=addon.missing_polish_price,
                missing_mortise_price=addon.missing_mortise_price,
            )

    return ProjectPayoutRead(
        project_id=project_id,
        contractor_id=contractor_id,
        total_paise=total,
        lines=[
            PayoutLine(
                item_kind=line.kind,
                type_code=line.type_code,
                item_count=line.item_count,
                rate_paise=line.rate_paise,
                earned_paise=line.earned_paise,
                mortise_earned_paise=line.mortise_earned_paise,
                polish_earned_paise=line.polish_earned_paise,
            )
            for line in _merge_lines(grouped_lines)
        ],
        unrated=[unrated[key] for key in sorted(unrated, key=lambda k: (k[0].value, k[1]))],
        unpriced_addons=[unpriced[code] for code in sorted(unpriced)],
    )


def _base_fittings(item: object, kind: ItemKind) -> list[FittingStatus]:
    return [
        FittingStatus(
            field=t.field,
            label=t.label,
            done=bool(getattr(item, t.field, False)),
            retention=t.retention,
        )
        for t in SUBTASKS_BY_KIND[kind]
    ]


def _addon_fittings(item: object, coat_tasks: tuple) -> list[FittingStatus]:
    coats = [
        FittingStatus(field=t.field, label=t.label, done=bool(getattr(item, t.field, False)), retention=False)
        for t in coat_tasks
    ]
    tail = [
        FittingStatus(field=field, label=label, done=bool(getattr(item, field, False)), retention=retention)
        for field, label, retention in _SHARED_TAIL
    ]
    return coats + tail


def _door_streams(
    door: object, rate: int | None, addon: DoorAddon | None
) -> list[RevenueStream]:
    pct = progress_pct(door, ItemKind.DOOR)
    streams = [
        RevenueStream(
            stream="base",
            label="Base",
            progress_pct=pct,
            expected_paise=rate,
            earned_paise=0 if rate is None else (rate * pct) // 100,
            fittings=_base_fittings(door, ItemKind.DOOR),
        )
    ]
    if addon and addon.has_mortise:
        lock_task = next(t for t in DOOR_SUBTASKS if t.field == "lock_fitting")
        streams.append(
            RevenueStream(
                stream="mortise",
                label="Mortise Lock",
                progress_pct=mortise_progress_pct(door),
                expected_paise=addon.mortise_price_paise,
                earned_paise=(
                    0
                    if not addon.mortise_price_paise
                    else (addon.mortise_price_paise * mortise_progress_pct(door)) // 100
                ),
                fittings=_addon_fittings(door, (lock_task,)),
            )
        )
    if addon and addon.has_polish:
        streams.append(
            RevenueStream(
                stream="polish",
                label="Polish",
                progress_pct=polish_progress_pct(door),
                expected_paise=addon.polish_price_paise,
                earned_paise=(
                    0
                    if not addon.polish_price_paise
                    else (addon.polish_price_paise * polish_progress_pct(door)) // 100
                ),
                fittings=_addon_fittings(door, POLISH_SUBTASKS),
            )
        )
    return streams


def _item_row(
    ctx: ItemContext,
    pricer: Pricer,
    credited_paise: int,
    contractor_names: dict[int, str],
) -> ItemPayoutRow:
    rate = pricer.rate(ctx)
    addon = pricer.addon(ctx)
    pct = progress_pct(ctx.item, ctx.kind)
    live = pricer.earned(ctx)
    return ItemPayoutRow(
        id=ctx.item.id,
        floor_number=ctx.floor_number,
        flat_number=ctx.flat_number,
        item_kind=ctx.kind,
        type_code=getattr(
            ctx.item, "door_type" if ctx.kind is ItemKind.DOOR else "frame_type", None
        ),
        opening_side=(
            getattr(ctx.item, "opening_side", None) if ctx.kind is ItemKind.DOOR else None
        ),
        contractor_id=ctx.contractor_id,
        contractor_name=(
            contractor_names.get(ctx.contractor_id) if ctx.contractor_id else None
        ),
        progress_pct=pct,
        fittings=_base_fittings(ctx.item, ctx.kind),
        expected_paise=pricer.expected(ctx),
        earned_paise=max(0, live - credited_paise),
        credited_paise=credited_paise,
        streams=_door_streams(ctx.item, rate, addon) if ctx.kind is ItemKind.DOOR else [],
    )


def _contractor_names(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {
        c.id: c.name for c in db.scalars(select(Contractor).where(Contractor.id.in_(ids)))
    }


def project_item_breakdown(
    db: Session, project_id: int, contractor_id: int | None = None
) -> list[ItemPayoutRow]:
    """One row per door/frame with its floor/flat, holder, fitting status,
    expected and earned. Optionally narrowed to one contractor's items."""
    book = rate_service.rate_book(db, project_id)
    pricer = Pricer(book)
    contexts = _contexts(_load_project(db, project_id))
    if contractor_id is not None:
        contexts = [c for c in contexts if c.contractor_id == contractor_id]
    credited = credits_by_item(db, project_id)
    names = _contractor_names(db, {c.contractor_id for c in contexts if c.contractor_id})

    # Only priced items appear — an unrated type earns nothing, so it has no place
    # in a payout breakdown (the rate card is where unpriced types are surfaced).
    # A door with no base rate but a priced add-on still counts as "priced" here.
    rows: list[ItemPayoutRow] = []
    for ctx in contexts:
        rate = pricer.rate(ctx)
        addon = pricer.addon(ctx)
        has_addon_price = addon and (
            (addon.has_polish and addon.polish_price_paise)
            or (addon.has_mortise and addon.mortise_price_paise)
        )
        if rate is not None or has_addon_price:
            rows.append(
                _item_row(
                    ctx, pricer, credited.get((ctx.kind.value, ctx.item.id), 0), names
                )
            )
    return rows


def _contract_value(items: list[ItemPayoutRow]) -> int:
    """The contractor's total contract value: every rated item's full payout
    at 100% (sum of expected_paise). Auto-derived from the rate card."""
    return sum(i.expected_paise or 0 for i in items)


def project_payment_view(db: Session, project: Project) -> ProjectPaymentView:
    """Everything the payment page needs: the project's totals, plus one
    section per contractor who has worked on it."""
    earnings = project_earnings_split(db, project.id)
    payments = payment_service.for_project(db, project.id)
    items = project_item_breakdown(db, project.id)

    contractor_ids = set(earnings.by_contractor) | {p.contractor_id for p in payments}
    names = _contractor_names(db, contractor_ids)
    paid_by_contractor: dict[int, int] = {}
    for payment in payments:
        paid_by_contractor[payment.contractor_id] = (
            paid_by_contractor.get(payment.contractor_id, 0) + payment.amount_paise
        )

    sections = []
    for contractor_id in sorted(contractor_ids):
        earning = earnings.by_contractor.get(contractor_id)
        earned = earning.total_paise if earning else 0
        paid = paid_by_contractor.get(contractor_id, 0)
        own_items = [i for i in items if i.contractor_id == contractor_id]
        sections.append(
            ContractorPaymentSection(
                contractor_id=contractor_id,
                contractor_name=names.get(contractor_id),
                total_cost_paise=_contract_value(own_items),
                earned_paise=earned,
                credited_paise=earning.credited_paise if earning else 0,
                paid_paise=paid,
                balance_paise=earned - paid,
                item_count=len(own_items),
                payments=[
                    ContractorPaymentRead.model_validate(p)
                    for p in payments
                    if p.contractor_id == contractor_id
                ],
            )
        )

    earned_total = earnings.total_paise
    paid_total = sum(p.amount_paise for p in payments)
    return ProjectPaymentView(
        project_id=project.id,
        project_name=project.name,
        contractor_id=project.contractor_id,
        contractor_name=names.get(project.contractor_id) if project.contractor_id else None,
        total_cost_paise=_contract_value(items),
        earned_paise=earned_total,
        paid_paise=paid_total,
        balance_paise=earned_total - paid_total,
        unassigned_earned_paise=earnings.unassigned_paise,
        contractors=sections,
        items=items,
        payments=[ContractorPaymentRead.model_validate(p) for p in payments],
    )


def all_projects_summary(db: Session) -> list[AccountsProjectSummary]:
    """One row per active project, for the Accounts landing page: contract
    value, earned/paid/balance, and how many expenses are waiting on their
    approval. Completed projects don't clutter this queue."""
    projects = db.scalars(
        select(Project)
        .where(Project.status == ProjectStatus.ACTIVE.value)
        .order_by(Project.id)
    ).all()
    pending_expenses = dict(
        db.execute(
            select(ProjectExpense.project_id, func.count())
            .where(ProjectExpense.status == ReviewStatus.PENDING.value)
            .group_by(ProjectExpense.project_id)
        ).all()
    )
    accepted_expenses = dict(
        db.execute(
            select(ProjectExpense.project_id, func.sum(ProjectExpense.amount_paise))
            .where(ProjectExpense.status == ReviewStatus.ACCEPTED.value)
            .group_by(ProjectExpense.project_id)
        ).all()
    )

    summaries = []
    for p in projects:
        earnings = project_earnings_split(db, p.id)
        paid = sum(pay.amount_paise for pay in payment_service.for_project(db, p.id))
        items = project_item_breakdown(db, p.id)
        earned = earnings.total_paise
        names = _contractor_names(db, set(earnings.by_contractor))
        summaries.append(AccountsProjectSummary(
            project_id=p.id,
            project_name=p.name,
            contractor_name=_joined_names(names),
            contractor_count=len(names),
            pending_expense_count=pending_expenses.get(p.id, 0),
            total_cost_paise=_contract_value(items),
            earned_paise=earned,
            paid_paise=paid,
            total_expense_paise=accepted_expenses.get(p.id, 0),
            balance_paise=earned - paid,
        ))
    return summaries


def _joined_names(names: dict[int, str]) -> str | None:
    """One label for however many contractors are on a project. The field is a
    single line in a table, so past the second name it counts rather than
    wrapping."""
    ordered = [names[key] for key in sorted(names)]
    if not ordered:
        return None
    if len(ordered) <= 2:
        return " · ".join(ordered)
    return f"{ordered[0]} +{len(ordered) - 1} more"


def contractor_payout(db: Session, contractor: Contractor) -> ContractorPayoutRead:
    """Everything one contractor is owed, across every project they hold work
    on or have been credited for."""
    project_ids = assignment_service.project_ids_for(db, contractor.id)
    projects = db.scalars(
        select(Project).where(Project.id.in_(project_ids)).order_by(Project.id)
    ).all() if project_ids else []
    paid = payment_service.paid_by_project(db, contractor.id)

    lines: list[ContractorProjectPayout] = []
    total = 0
    total_paid = 0
    for project in projects:
        earnings = project_earnings_split(db, project.id)
        earning = earnings.by_contractor.get(contractor.id)
        earned = earning.total_paise if earning else 0
        paid_paise = paid.get(project.id, 0)
        total += earned
        total_paid += paid_paise
        lines.append(
            ContractorProjectPayout(
                project_id=project.id,
                project_name=project.name,
                total_paise=earned,
                credited_paise=earning.credited_paise if earning else 0,
                paid_paise=paid_paise,
                balance_paise=earned - paid_paise,
                scope_label=assignment_service.scope_label(db, project, contractor.id),
                unrated_count=len(project_payout(db, project.id, contractor.id).unrated),
            )
        )

    return ContractorPayoutRead(
        contractor_id=contractor.id,
        total_paise=total,
        paid_paise=total_paid,
        balance_paise=total - total_paid,
        projects=lines,
    )
