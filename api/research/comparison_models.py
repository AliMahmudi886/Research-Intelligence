from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKeyConstraint, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, new_id, utc_now


class ComparisonReview(Base):
    __tablename__ = "comparison_reviews"
    __table_args__ = (
        ForeignKeyConstraint(["project_id", "left_id"], ["library_items.project_id", "library_items.publication_id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["project_id", "right_id"], ["library_items.project_id", "library_items.publication_id"], ondelete="CASCADE"),
        UniqueConstraint("project_id", "left_id", "right_id", "revision"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    left_id: Mapped[str] = mapped_column(String(36))
    right_id: Mapped[str] = mapped_column(String(36))
    revision: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[str] = mapped_column(String(64))
    decision: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
