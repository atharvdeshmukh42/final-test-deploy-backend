from sqlalchemy import Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base


class MortiseLockType(Base):
    """A mortise lock type defined for one project, with its own measurements.

    Mortise locks are door-specific (never frame-specific): a rate card row for
    a door type may point at one of these to say "doors of this type get this
    lock". Scoped per project, matching how rates and tolerances work.
    """

    __tablename__ = "mortise_lock_types"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_mortise_lock_type_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    height_from_bottom: Mapped[float] = mapped_column(Float, nullable=False)
    width_from_side: Mapped[float] = mapped_column(Float, nullable=False)
    lock_height: Mapped[float] = mapped_column(Float, nullable=False)
    lock_thickness: Mapped[float] = mapped_column(Float, nullable=False)
    lock_width: Mapped[float] = mapped_column(Float, nullable=False)
    lock_inner_thickness: Mapped[float] = mapped_column(Float, nullable=False)

    project: Mapped["Project"] = relationship(  # noqa: F821
        back_populates="mortise_lock_types"
    )
    rates: Mapped[list["ProjectRate"]] = relationship(  # noqa: F821
        back_populates="mortise_lock_type"
    )
