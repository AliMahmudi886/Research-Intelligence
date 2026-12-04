import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.requests import ClientDisconnect

from .document_models import Annotation, Document, Page, ParseRun, Passage
from .document_storage import blob_path, data_root, image_path
from .pdf_contract import MAX_BYTES, MAX_PAGES, PARSER


MAX_PROJECT_BYTES = 1024 * 1024 * 1024
MAX_RUNS_PER_DOCUMENT = 5
PASSAGE_SEARCH_LIMIT = 40
ACTIVE_STATES = {"queued", "processing"}
READABLE_STATES = {"ready", "partial"}
PROCESSING_RIGHTS = {"user_attested_processing"}


class AnnotationInput(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class AnnotationEdit(AnnotationInput):
    expected_body: Annotated[str, StringConstraints(min_length=1, max_length=4000)]


def filename_label(value):
    name = value.split("/")[-1].split("\\")[-1]
    result = "".join(c for c in name if c.isprintable()).strip()[:160]
    return result or "Research document.pdf"


def run_view(run):
    return {"id": run.id, "state": run.state, "error": run.error, "parser": run.parser,
            "created_at": run.created_at, "finished_at": run.finished_at, "attempt": run.attempt}


def annotation_view(note):
    return {"id": note.id, "body": note.body, "created_at": note.created_at}


def passage_view(passage):
    return {"id": passage.id, "page_number": passage.page_number, "start": passage.start, "end": passage.end,
            "excerpt": passage.excerpt, "sha256": passage.digest, "boxes": passage.boxes}


def document_view(db, document):
    runs = db.scalars(select(ParseRun).where(ParseRun.document_id == document.id)
                     .order_by(ParseRun.created_at.desc(), ParseRun.id)).all()
    return {"id": document.id, "filename": document.filename, "sha256": document.digest,
            "byte_count": document.byte_count, "rights_basis": document.rights_basis,
            "created_at": document.created_at, "runs": [run_view(run) for run in runs]}


def register_document_routes(api, session_dependency, owner_dependency, project_scope, item_scope, lock):
    DB = Annotated[Session, Depends(session_dependency)]
    Owner = Annotated[str, Depends(owner_dependency)]
    prefix = "/v1/projects/{project_id}/papers/{paper_id}/documents"
    run_prefix = prefix + "/{document_id}/runs/{run_id}"

    def scoped_document(db, actor, project_id, paper_id, document_id):
        project_scope(db, project_id, actor)
        document = db.scalar(select(Document).where(
            Document.id == document_id, Document.project_id == project_id, Document.publication_id == paper_id,
        ))
        if document is None:
            raise HTTPException(404, "document_missing")
        return document

    def readable_run(db, actor, project_id, paper_id, document_id, run_id):
        document = scoped_document(db, actor, project_id, paper_id, document_id)
        run = db.get(ParseRun, run_id)
        if (document.rights_basis not in PROCESSING_RIGHTS or run is None
                or run.document_id != document.id or run.state not in READABLE_STATES):
            raise HTTPException(404, "readable_run_missing")
        return run

    def store_upload(db, actor, project_id, paper_id, filename, temporary, digest, size):
        lock(db, f"document-project:{project_id}")
        document = db.scalar(select(Document).where(
            Document.project_id == project_id, Document.publication_id == paper_id, Document.digest == digest,
        ))
        if document:
            existing = blob_path(document.id)
            if not existing.is_file():
                temporary.replace(existing)
            db.commit()
            return document_view(db, document)
        current_bytes = db.scalar(select(func.coalesce(func.sum(Document.byte_count), 0)).where(
            Document.project_id == project_id,
        ))
        if current_bytes + size > MAX_PROJECT_BYTES:
            raise HTTPException(413, "project_storage_limit")
        document = Document(project_id=project_id, publication_id=paper_id, filename=filename_label(filename),
                            digest=digest, byte_count=size, approval_actor=actor)
        db.add(document)
        db.flush()
        db.add(ParseRun(document_id=document.id, parser=PARSER))
        destination = blob_path(document.id)
        temporary.replace(destination)
        try:
            db.commit()
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return document_view(db, document)

    @api.get("/v1/projects/{project_id}/paper-pdf-status")
    def paper_pdf_status(project_id: str, actor: Owner, db: DB) -> dict[str, str]:
        project_scope(db, project_id, actor)
        latest = db.execute(select(Document.publication_id, Document.rights_basis, ParseRun.state)
                            .outerjoin(ParseRun, ParseRun.document_id == Document.id)
                            .where(Document.project_id == project_id)
                            .distinct(Document.publication_id)
                            .order_by(Document.publication_id, Document.created_at.desc(), Document.id,
                                      ParseRun.created_at.desc(), ParseRun.id))
        return {paper: (state or "unavailable") if rights in PROCESSING_RIGHTS else "unavailable"
                for paper, rights, state in latest}

    @api.get(prefix)
    def documents(project_id: str, paper_id: str, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        item_scope(db, project_id, paper_id)
        records = db.scalars(select(Document).where(
            Document.project_id == project_id, Document.publication_id == paper_id,
        ).order_by(Document.created_at.desc(), Document.id)).all()
        return [document_view(db, doc) for doc in records]

    @api.post(prefix, status_code=202)
    async def upload_document(project_id: str, paper_id: str, actor: Owner, db: DB, request: Request,
                              name: Annotated[str, Query(max_length=220)] = "Research document.pdf"):
        if request.headers.get("x-research-processing") != "authorized":
            raise HTTPException(422, "rights_attestation_required")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/pdf":
            raise HTTPException(415, "pdf_required")
        content_length = request.headers.get("content-length")
        if content_length:
            if not re.fullmatch(r"[0-9]{1,15}", content_length):
                raise HTTPException(400, "invalid_length")
            if int(content_length) > MAX_BYTES:
                raise HTTPException(413, "pdf_size_limit")

        def verify_scope():
            project_scope(db, project_id, actor)
            item_scope(db, project_id, paper_id)
            db.rollback()  # Avoid holding a DB connection while the browser streams the upload.

        await run_in_threadpool(verify_scope)
        root = data_root() / "originals"
        root.mkdir(parents=True, exist_ok=True)
        descriptor, path = tempfile.mkstemp(prefix=".upload-", dir=root)
        temporary = Path(path)
        digest = hashlib.sha256()
        size = 0
        signature = bytearray()
        try:
            with os.fdopen(descriptor, "wb") as target:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise HTTPException(413, "pdf_size_limit")
                    if len(signature) < 8:
                        signature.extend(chunk[:8 - len(signature)])
                        if len(signature) == 8 and not re.fullmatch(rb"%PDF-[12]\.[0-9]", signature):
                            raise HTTPException(415, "invalid_pdf_signature")
                    digest.update(chunk)
                    target.write(chunk)
                if len(signature) < 8:
                    raise HTTPException(415, "invalid_pdf_signature")
                if content_length and size != int(content_length):
                    raise HTTPException(400, "incomplete_pdf")
                target.flush()
                os.fsync(target.fileno())
            return await run_in_threadpool(
                store_upload, db, actor, project_id, paper_id, name, temporary, digest.hexdigest(), size,
            )
        except ClientDisconnect:
            raise HTTPException(400, "incomplete_pdf") from None
        finally:
            temporary.unlink(missing_ok=True)

    @api.post(prefix + "/{document_id}/runs", status_code=202)
    def reprocess_document(project_id: str, paper_id: str, document_id: str, actor: Owner, db: DB):
        document = scoped_document(db, actor, project_id, paper_id, document_id)
        if document.rights_basis not in PROCESSING_RIGHTS:
            raise HTTPException(404, "document_missing")
        lock(db, f"parse-document:{document_id}")
        runs = db.scalars(select(ParseRun).where(ParseRun.document_id == document.id)
                         .order_by(ParseRun.created_at.desc())).all()
        for previous in runs:
            if previous.state in ACTIVE_STATES:
                return run_view(previous)
        if len(runs) >= MAX_RUNS_PER_DOCUMENT:
            raise HTTPException(409, "reprocess_limit")
        run = ParseRun(document_id=document.id, parser=PARSER)
        db.add(run)
        db.commit()
        return run_view(run)

    @api.get(run_prefix + "/pages")
    def pages(project_id: str, paper_id: str, document_id: str, run_id: str, actor: Owner, db: DB):
        run = readable_run(db, actor, project_id, paper_id, document_id, run_id)
        rows = db.scalars(select(Page).where(Page.run_id == run.id).order_by(Page.number))
        return [{"number": page.number, "width": page.width, "height": page.height, "quality": page.quality}
                for page in rows]

    @api.get(run_prefix + "/pages/{number}")
    def page_text(project_id: str, paper_id: str, document_id: str, run_id: str,
                  number: int, actor: Owner, db: DB):
        run = readable_run(db, actor, project_id, paper_id, document_id, run_id)
        page = db.get(Page, (run.id, number))
        if page is None:
            raise HTTPException(404, "page_missing")
        rows = db.scalars(select(Passage).where(Passage.run_id == run.id, Passage.page_number == number)
                         .order_by(Passage.start))
        return {"number": number, "width": page.width, "height": page.height, "quality": page.quality,
                "text": page.text, "passages": [passage_view(row) for row in rows]}

    @api.get(run_prefix + "/pages/{number}/image")
    def page_image(project_id: str, paper_id: str, document_id: str, run_id: str,
                   number: int, actor: Owner, db: DB):
        run = readable_run(db, actor, project_id, paper_id, document_id, run_id)
        if not run.artifact_key or not 1 <= number <= MAX_PAGES or db.get(Page, (run.id, number)) is None:
            raise HTTPException(404, "page_missing")
        path = image_path(run.artifact_key, number)
        if not path.is_file():
            raise HTTPException(404, "render_missing")
        return FileResponse(path, media_type="image/png", headers={"Content-Security-Policy": "default-src 'none'"})

    @api.get(run_prefix + "/passages/{passage_id}")
    def read_passage(project_id: str, paper_id: str, document_id: str, run_id: str,
                     passage_id: str, actor: Owner, db: DB):
        run = readable_run(db, actor, project_id, paper_id, document_id, run_id)
        row = db.get(Passage, passage_id)
        if row is None or row.run_id != run.id:
            raise HTTPException(404, "passage_missing")
        annotations = db.scalars(select(Annotation).where(
            Annotation.passage_id == row.id, Annotation.actor == actor
        ).order_by(Annotation.created_at, Annotation.id))
        return {**passage_view(row), "annotations": [annotation_view(note) for note in annotations]}

    @api.get(run_prefix + "/passage-search")
    def search_passages(project_id: str, paper_id: str, document_id: str, run_id: str, actor: Owner, db: DB,
                        q: Annotated[str, Query(min_length=1, max_length=220)]):
        run = readable_run(db, actor, project_id, paper_id, document_id, run_id)
        phrase = " ".join(q.split())
        if not phrase:
            raise HTTPException(422, "search_phrase_required")
        rows = db.execute(select(Passage.id, Passage.page_number, Passage.excerpt).where(
            Passage.run_id == run.id, Passage.excerpt.icontains(phrase, autoescape=True),
        ).order_by(Passage.page_number, Passage.start).limit(PASSAGE_SEARCH_LIMIT + 1)).all()
        return {"matches": [{"id": row.id, "page_number": row.page_number, "excerpt": row.excerpt}
                            for row in rows[:PASSAGE_SEARCH_LIMIT]],
                "truncated": len(rows) > PASSAGE_SEARCH_LIMIT}

    @api.post(run_prefix + "/passages/{passage_id}/annotations", status_code=201)
    def annotate(project_id: str, paper_id: str, document_id: str, run_id: str, passage_id: str,
                 data: AnnotationInput, actor: Owner, db: DB):
        run = readable_run(db, actor, project_id, paper_id, document_id, run_id)
        row = db.get(Passage, passage_id)
        if row is None or row.run_id != run.id:
            raise HTTPException(404, "passage_missing")
        note = Annotation(passage_id=row.id, actor=actor, body=data.body)
        db.add(note)
        db.commit()
        return annotation_view(note)

    @api.put(run_prefix + "/passages/{passage_id}/annotations/{annotation_id}")
    def edit_annotation(project_id: str, paper_id: str, document_id: str, run_id: str, passage_id: str,
                        annotation_id: str, data: AnnotationEdit, actor: Owner, db: DB):
        run = readable_run(db, actor, project_id, paper_id, document_id, run_id)
        note = db.scalar(select(Annotation).join(Passage, Passage.id == Annotation.passage_id).where(
            Annotation.id == annotation_id, Annotation.actor == actor, Passage.id == passage_id,
            Passage.run_id == run.id,
        ).with_for_update(of=Annotation))
        if note is None:
            raise HTTPException(404, "annotation_missing")
        if note.body != data.expected_body and note.body != data.body:
            raise HTTPException(409, "annotation_edit_conflict")
        note.body = data.body
        db.commit()
        return annotation_view(note)
