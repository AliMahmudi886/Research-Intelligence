from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, new_id, utc_now


class Extraction(Base):
    __tablename__ = "evidence_extractions"
    __table_args__ = (
        UniqueConstraint("parse_run_id", "schema_version", "engine", "source_fingerprint"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    parse_run_id: Mapped[str] = mapped_column(ForeignKey("document_parse_runs.id", ondelete="CASCADE"), index=True)
    schema_version: Mapped[str] = mapped_column(String(30))
    engine: Mapped[str] = mapped_column(String(70))
    parser: Mapped[str] = mapped_column(String(100))
    source_fingerprint: Mapped[str] = mapped_column(String(64))
    input_fingerprint: Mapped[str] = mapped_column(String(64))
    document_digest: Mapped[str] = mapped_column(String(64))
    scope: Mapped[dict] = mapped_column(JSON)
    proposals: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class EvidenceReview(Base):
    __tablename__ = "evidence_reviews"
    __table_args__ = (UniqueConstraint("extraction_id", "field", "revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    extraction_id: Mapped[str] = mapped_column(ForeignKey("evidence_extractions.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String(30))
    revision: Mapped[int] = mapped_column(Integer)
    decision: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
