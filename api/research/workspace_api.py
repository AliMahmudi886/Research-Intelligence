from typing import Annotated, Literal

import hashlib

from fastapi import Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from .comparison import current_snapshots
from .document_api import PROCESSING_RIGHTS, READABLE_STATES
from .document_models import Annotation, Document, ParseRun, Passage
from .evidence import PassageId, fingerprint
from .models import LibraryItem, Publication, utc_now
from .workspace_formats import BIBLIOGRAPHIC_RIGHTS, EXPORT_PROFILE, bibliography, bibtex, markdown, pdf_notes_markdown
from .workspace_models import DraftApproval, DraftRevision, LiteratureDraft, WorkspaceExport, WorkspaceNote

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24_000)]
MAX_BIB_ENTRIES = 200
MAX_CITATIONS = 30
PDF_NOTES_PER_PAGE = 20


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoteInput(Input):
    title: Title
    body: Body
    expected_version: int = Field(default=0, ge=0)


class CitationInput(Input):
    paper_id: PassageId
    passage_id: PassageId | None = None


class DraftInput(Input):
    title: Title
    body: Body
    expected_revision: int = Field(default=0, ge=0)
    citations: list[CitationInput] = Field(default_factory=list, max_length=MAX_CITATIONS)

    @model_validator(mode="after")
    def unique_citations(self):
        if len({(item.paper_id, item.passage_id) for item in self.citations}) != len(self.citations):
            raise ValueError("Duplicate citation")
        return self


class ApprovalInput(Input):
    revision: int = Field(ge=1)
    digest: Digest
    rights_attested: Literal[True]


def download(value, media, name):
    return Response(content=value, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


def register_workspace_routes(api, session_dependency, owner_dependency, project_scope, lock,
                              canonical_metadata, observation_events, origin):
    DB = Annotated[Session, Depends(session_dependency)]
    Owner = Annotated[str, Depends(owner_dependency)]
    prefix = "/v1/projects/{project_id}/workspace"

    def note_view(note):
        return {"id": note.id, "title": note.title, "body": note.body,
                "version": note.version, "updated_at": note.updated_at}

    @api.get(prefix + "/notes")
    def notes(project_id: str, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        return [note_view(row) for row in db.scalars(select(WorkspaceNote).where(WorkspaceNote.project_id == project_id)
                                                        .order_by(WorkspaceNote.updated_at.desc(), WorkspaceNote.id))]

    def pdf_notes_query(project_id, actor, q, paper_id):
        query = (select(
            Annotation.id, Annotation.body, Annotation.created_at, Passage.id.label("passage_id"),
            Passage.page_number, Passage.excerpt, ParseRun.id.label("run_id"),
            Document.id.label("document_id"), Document.publication_id.label("paper_id"), Document.filename,
        ).select_from(Annotation).join(Passage, Passage.id == Annotation.passage_id)
            .join(ParseRun, ParseRun.id == Passage.run_id).join(Document, Document.id == ParseRun.document_id)
            .where(Document.project_id == project_id, Annotation.actor == actor,
                   Document.rights_basis.in_(PROCESSING_RIGHTS), ParseRun.state.in_(READABLE_STATES)))
        phrase = q.strip()
        if phrase:
            query = query.where(or_(Annotation.body.icontains(phrase, autoescape=True),
                                    Passage.excerpt.icontains(phrase, autoescape=True)))
        if paper_id:
            query = query.where(Document.publication_id == paper_id)
        return query.order_by(Annotation.created_at.desc(), Annotation.id)

    @api.get(prefix + "/pdf-notes")
    def pdf_notes(project_id: str, actor: Owner, db: DB, offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
                  q: Annotated[str, Query(max_length=220)] = "", paper_id: PassageId | None = None):
        project_scope(db, project_id, actor)
        query = pdf_notes_query(project_id, actor, q, paper_id)
        rows = db.execute(query.offset(offset).limit(PDF_NOTES_PER_PAGE + 1)).mappings().all()
        return {"notes": [dict(row) for row in rows[:PDF_NOTES_PER_PAGE]],
                "previous_offset": max(0, offset - PDF_NOTES_PER_PAGE) if offset else None,
                "next_offset": offset + PDF_NOTES_PER_PAGE if len(rows) > PDF_NOTES_PER_PAGE else None}

    @api.get(prefix + "/pdf-notes/markdown")
    def export_pdf_notes(project_id: str, actor: Owner, db: DB,
                         q: Annotated[str, Query(max_length=220)] = "", paper_id: PassageId | None = None):
        project_scope(db, project_id, actor)
        query = pdf_notes_query(project_id, actor, q, paper_id)
        rows = db.execute(query.with_only_columns(
            Annotation.body, Passage.id.label("passage_id"), Passage.page_number, ParseRun.id.label("run_id"),
            Document.id.label("document_id"), Document.publication_id.label("paper_id"), Document.filename,
        )).mappings()
        return download(pdf_notes_markdown(rows, project_id, origin), "text/markdown", "pdf-notes.md")

    @api.post(prefix + "/notes", status_code=201)
    def create_note(project_id: str, data: NoteInput, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        if data.expected_version != 0:
            raise HTTPException(409, "note_version_conflict")
        note = WorkspaceNote(project_id=project_id, title=data.title, body=data.body)
        db.add(note)
        db.commit()
        return note_view(note)

    @api.put(prefix + "/notes/{note_id}")
    def revise_note(project_id: str, note_id: PassageId, data: NoteInput, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        row = db.scalar(select(WorkspaceNote).where(WorkspaceNote.id == note_id, WorkspaceNote.project_id == project_id)
                        .with_for_update())
        if row is None:
            raise HTTPException(404, "note_missing")
        if data.expected_version != row.version:
            raise HTTPException(409, "note_version_conflict")
        row.title, row.body = data.title, data.body
        row.version += 1
        row.updated_at = utc_now()
        db.commit()
        return note_view(row)

    def publication_records(db, project_id, ids=None):
        query = select(Publication).join(LibraryItem, LibraryItem.publication_id == Publication.id).where(
            LibraryItem.project_id == project_id, LibraryItem.screening != "excluded",
            LibraryItem.rights_basis.in_(BIBLIOGRAPHIC_RIGHTS),
        ).order_by(Publication.id)
        if ids is not None:
            query = query.where(Publication.id.in_(ids))
        return db.scalars(query.limit(MAX_BIB_ENTRIES + 1)).all()

    def resolve_sources(db, project_id, content):
        refs = content["citations"]
        ids = sorted({item["paper_id"] for item in refs})
        if not ids:
            return fingerprint([]), []
        papers = {row.id: row for row in publication_records(db, project_id, ids)}
        snapshots = current_snapshots(db, project_id, ids, canonical_metadata, observation_events)
        sources = []
        for ref in refs:
            identifier = ref["paper_id"]
            paper, snapshot = papers.get(identifier), snapshots.get(identifier)
            if not paper or not snapshot or snapshot["retracted"]:
                return None, []
            source = {**ref, "bibliography": bibliography(paper, snapshot["metadata"]),
                      "source_status": snapshot["source_hash"], "source_notice_count": snapshot["source_notices"]}
            if ref["passage_id"]:
                match = next(((row["review_id"], anchor) for row in snapshot["fields"].values()
                              if row["state"] == "accepted" for anchor in row["evidence"]
                              if anchor["id"] == ref["passage_id"]), None)
                if match is None:
                    return None, []
                review_id, anchor = match
                source.update({key: anchor[key] for key in ("run_id", "document_id", "page", "sha256")})
                source["review_id"] = review_id
            sources.append(source)
        return fingerprint(sources), sources

    @api.get(prefix + "/citation-options")
    def citation_options(project_id: str, paper_id: PassageId, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        digest, result = resolve_sources(db, project_id, {"citations": [{"paper_id": paper_id, "passage_id": None}]})
        if digest is None:
            raise HTTPException(404, "citation_unavailable")
        snapshot = current_snapshots(db, project_id, [paper_id], canonical_metadata, observation_events)[paper_id]
        seen = {}
        for row in snapshot["fields"].values():
            if row["state"] == "accepted":
                for anchor in row["evidence"]:
                    seen[anchor["id"]] = {"passage_id": anchor["id"], "page": anchor["page"], "excerpt": anchor["excerpt"]}
        return {"bibliography": result[0]["bibliography"], "passages": list(seen.values())}

    def revision_for(db, draft):
        return db.scalar(select(DraftRevision).where(DraftRevision.draft_id == draft.id)
                         .order_by(DraftRevision.number.desc()).limit(1))

    def resolve_draft(db, project_id, draft_id, actor, writing=False):
        project_scope(db, project_id, actor)
        if writing:
            lock(db, f"literature-draft:{project_id}:{draft_id}")
        row = db.scalar(select(LiteratureDraft).where(LiteratureDraft.id == draft_id,
                                                      LiteratureDraft.project_id == project_id))
        if row is None:
            raise HTTPException(404, "draft_missing")
        return row

    def revision_digest(content, sources, number):
        return fingerprint({"profile": EXPORT_PROFILE, "revision": number, "content": content, "sources": sources})

    def snapshot(db, draft, revision):
        source_digest, sources = resolve_sources(db, draft.project_id, revision.content)
        fresh = (source_digest is not None and source_digest == revision.source_digest
                 and revision_digest(revision.content, source_digest, revision.number) == revision.digest)
        approval = db.get(DraftApproval, (draft.id, revision.number))
        approved = fresh and approval and approval.digest == revision.digest and approval.rights_attested
        return fresh, sources, approval if approved else None

    def revision_view(db, draft):
        revision = revision_for(db, draft)
        fresh, sources, approved = snapshot(db, draft, revision)
        history = db.scalars(select(DraftRevision).where(DraftRevision.draft_id == draft.id)
                             .order_by(DraftRevision.number.desc()).limit(30)).all()
        approved_numbers = set(db.scalars(select(DraftApproval.revision).where(DraftApproval.draft_id == draft.id)))
        return {
            "id": draft.id, "revision": revision.number, "digest": revision.digest, "content": revision.content,
            "sources_current": fresh, "sources": sources, "approved": bool(approved),
            "approval": {"actor": approved.actor, "created_at": approved.created_at} if approved else None,
            "history": [{"revision": item.number, "digest": item.digest, "title": item.content["title"],
                         "created_at": item.created_at, "was_approved": item.number in approved_numbers} for item in history],
        }

    def new_revision(db, draft, data, actor, previous=None):
        expected = previous.number if previous else 0
        if data.expected_revision != expected:
            raise HTTPException(409, "draft_revision_conflict")
        content = data.model_dump(exclude={"expected_revision"})
        source_digest, _ = resolve_sources(db, draft.project_id, content)
        if source_digest is None:
            raise HTTPException(422, "citation_unavailable")
        digest = revision_digest(content, source_digest, expected + 1)
        db.add(DraftRevision(draft_id=draft.id, number=expected + 1, content=content, source_digest=source_digest,
                             digest=digest, actor=actor))
        db.commit()
        return revision_view(db, draft)

    @api.get(prefix + "/drafts")
    def drafts(project_id: str, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        rows = db.execute(select(LiteratureDraft.id, DraftRevision).join(DraftRevision).where(
            LiteratureDraft.project_id == project_id,
        ).distinct(LiteratureDraft.id).order_by(LiteratureDraft.id, DraftRevision.number.desc())).all()
        return [{"id": identifier, "title": rev.content["title"], "revision": rev.number} for identifier, rev in rows]

    @api.post(prefix + "/drafts", status_code=201)
    def create_draft(project_id: str, data: DraftInput, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        draft = LiteratureDraft(project_id=project_id)
        db.add(draft)
        db.flush()
        return new_revision(db, draft, data, actor)

    @api.get(prefix + "/drafts/{draft_id}")
    def read_draft(project_id: str, draft_id: PassageId, actor: Owner, db: DB):
        draft = resolve_draft(db, project_id, draft_id, actor)
        return revision_view(db, draft)

    @api.get(prefix + "/drafts/{draft_id}/revisions/{number}")
    def read_draft_revision(project_id: str, draft_id: PassageId, number: int, actor: Owner, db: DB):
        draft = resolve_draft(db, project_id, draft_id, actor)
        revision = db.get(DraftRevision, (draft.id, number))
        if revision is None:
            raise HTTPException(404, "draft_revision_missing")
        return {"revision": revision.number, "content": revision.content}

    @api.post(prefix + "/drafts/{draft_id}/revisions", status_code=201)
    def edit_draft(project_id: str, draft_id: PassageId, data: DraftInput, actor: Owner, db: DB):
        draft = resolve_draft(db, project_id, draft_id, actor, writing=True)
        return new_revision(db, draft, data, actor, revision_for(db, draft))

    @api.post(prefix + "/drafts/{draft_id}/approval")
    def approve_draft(project_id: str, draft_id: PassageId, data: ApprovalInput, actor: Owner, db: DB):
        draft = resolve_draft(db, project_id, draft_id, actor, writing=True)
        revision = revision_for(db, draft)
        if (revision.number, revision.digest) != (data.revision, data.digest):
            raise HTTPException(409, "draft_revision_conflict")
        fresh, _, approval = snapshot(db, draft, revision)
        if not fresh:
            raise HTTPException(409, "draft_sources_changed")
        if not approval:
            db.add(DraftApproval(draft_id=draft.id, revision=revision.number, digest=revision.digest,
                                 actor=actor, rights_attested=True))
            db.commit()
        return revision_view(db, draft)

    @api.get(prefix + "/drafts/{draft_id}/markdown")
    def export_draft(project_id: str, draft_id: PassageId, revision: int, digest: Digest, actor: Owner, db: DB):
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        draft = resolve_draft(db, project_id, draft_id, actor)
        active = revision_for(db, draft)
        if (active.number, active.digest) != (revision, digest):
            raise HTTPException(409, "draft_revision_conflict")
        fresh, sources, approval = snapshot(db, draft, active)
        if not fresh:
            raise HTTPException(409, "draft_sources_changed")
        if not approval:
            raise HTTPException(409, "draft_approval_required")
        content = markdown(active.content, sources, project_id, origin)
        number = active.number
        db.add(WorkspaceExport(project_id=project_id, actor=actor, format="markdown", artifact_id=draft.id,
                               revision=number, digest=hashlib.sha256(content.encode()).hexdigest()))
        db.commit()
        return download(content, "text/markdown", f"literature-review-r{number}.md")

    @api.get(prefix + "/bibliography")
    def export_bibliography(project_id: str, actor: Owner, db: DB,
                            paper_id: Annotated[list[PassageId] | None, Query()] = None):
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        project_scope(db, project_id, actor)
        if paper_id is not None and len(paper_id) > MAX_BIB_ENTRIES:
            raise HTTPException(422, "bibliography_selection_limit")
        papers = publication_records(db, project_id, paper_id)
        if paper_id is not None and len(papers) != len(set(paper_id)):
            raise HTTPException(404, "citation_unavailable")
        if len(papers) > MAX_BIB_ENTRIES:
            raise HTTPException(422, "bibliography_selection_limit")
        snapshots = current_snapshots(db, project_id, [row.id for row in papers], canonical_metadata, observation_events)
        content = bibtex([bibliography(row, snapshots[row.id]["metadata"]) for row in papers])
        db.add(WorkspaceExport(project_id=project_id, actor=actor, format="bibtex",
                               digest=hashlib.sha256(content.encode()).hexdigest()))
        db.commit()
        return download(content, "application/x-bibtex; charset=utf-8", "project-library.bib")
