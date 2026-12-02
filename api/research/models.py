from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, ForeignKeyConstraint, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now():
    return datetime.now(timezone.utc)


def new_id():
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(160))
    question: Mapped[str] = mapped_column(Text)
    criteria: Mapped[str] = mapped_column(Text)


class Publication(Base):
    __tablename__ = "publication_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    identity: Mapped[str] = mapped_column(String(600), unique=True)
    doi: Mapped[str | None] = mapped_column(String(512))
    kind: Mapped[str] = mapped_column(String(80))


class Observation(Base):
    __tablename__ = "source_observations"
    __table_args__ = (
        UniqueConstraint("provider", "provider_id", "digest"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    publication_id: Mapped[str] = mapped_column(ForeignKey("publication_versions.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    provider_id: Mapped[str] = mapped_column(String(512))
    digest: Mapped[str] = mapped_column(String(64))
    fields: Mapped[dict] = mapped_column(JSON)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LibraryItem(Base):
    __tablename__ = "library_items"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    publication_id: Mapped[str] = mapped_column(ForeignKey("publication_versions.id"), primary_key=True)
    bookmarked: Mapped[bool] = mapped_column(Boolean, default=False)
    screening: Mapped[str] = mapped_column(String(16), default="pending")
    access_state: Mapped[str] = mapped_column(String(20), default="metadata_only")
    rights_basis: Mapped[str] = mapped_column(String(60), default="metadata_and_link_only")


class ReadingList(Base):
    __tablename__ = "reading_lists"
    __table_args__ = (UniqueConstraint("project_id", "name"), UniqueConstraint("project_id", "id"))

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))


class ListItem(Base):
    __tablename__ = "list_items"
    __table_args__ = (
        ForeignKeyConstraint(["project_id", "list_id"], ["reading_lists.project_id", "reading_lists.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["project_id", "publication_id"], ["library_items.project_id", "library_items.publication_id"], ondelete="CASCADE"),
    )

    project_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    list_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    publication_id: Mapped[str] = mapped_column(String(36), primary_key=True)
