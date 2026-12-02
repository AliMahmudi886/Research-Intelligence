from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, new_id, utc_now


class Document(Base):
    __tablename__ = "document_revisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "publication_id"], ["library_items.project_id", "library_items.publication_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("project_id", "publication_id", "digest"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    publication_id: Mapped[str] = mapped_column(String(36))
    digest: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(160))
    byte_count: Mapped[int] = mapped_column(Integer)
    approval_actor: Mapped[str] = mapped_column(String(64))
    rights_basis: Mapped[str] = mapped_column(String(64), default="user_attested_processing")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ParseRun(Base):
    __tablename__ = "document_parse_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("document_revisions.id", ondelete="CASCADE"), index=True)
    parser: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    error: Mapped[str | None] = mapped_column(String(60))
    artifact_key: Mapped[str | None] = mapped_column(String(36))
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Page(Base):
    __tablename__ = "document_pages"

    run_id: Mapped[str] = mapped_column(ForeignKey("document_parse_runs.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    quality: Mapped[str] = mapped_column(String(30))
    text: Mapped[str] = mapped_column(Text)


class Passage(Base):
    __tablename__ = "document_passages"
    __table_args__ = (
        ForeignKeyConstraint(["run_id", "page_number"], ["document_pages.run_id", "document_pages.number"], ondelete="CASCADE"),
        UniqueConstraint("run_id", "page_number", "start"),
        Index("ix_document_passages_english", text("to_tsvector('english'::regconfig, excerpt)"), postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(String(36))
    page_number: Mapped[int] = mapped_column(Integer)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    excerpt: Mapped[str] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(String(64))
    boxes: Mapped[list] = mapped_column(JSON)


class Annotation(Base):
    __tablename__ = "passage_annotations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    passage_id: Mapped[str] = mapped_column(ForeignKey("document_passages.id", ondelete="CASCADE"), index=True)
    actor: Mapped[str] = mapped_column(String(64))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
