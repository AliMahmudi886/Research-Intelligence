from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from .document_models import Document, Page, ParseRun, Passage
from .document_api import PROCESSING_RIGHTS, READABLE_STATES
from .evidence import (
    ENGINE, MAX_INPUT, SCHEMA, FieldName, ReviewInput, anchor, extract_proposals, fingerprint,
    source_snapshot, validate_review, verify_anchor,
)
from .evidence_models import EvidenceReview, Extraction


def extraction_view(db, record, stale, notice_count, retracted):
    reviews = db.scalars(select(EvidenceReview).where(EvidenceReview.extraction_id == record.id)
                         .order_by(EvidenceReview.field, EvidenceReview.revision.desc())).all()
    history = {}
    for review in reviews:
        history.setdefault(review.field, []).append({
            "revision": review.revision, "actor": review.actor, "created_at": review.created_at, **review.decision,
        })
    # Rejected, unresolved or superseded decisions stay in history. Current
    # summaries can only use the most recent explicit accepted value.
    summary = {}
    if not stale and not retracted:
        summary = {field: rows[0] for field, rows in history.items() if rows[0]["outcome"] == "accepted"}
    return {
        "id": record.id, "parse_run_id": record.parse_run_id, "parser": record.parser, "engine": record.engine,
        "schema_version": record.schema_version, "document_sha256": record.document_digest,
        "input_sha256": record.input_fingerprint, "source_sha256": record.source_fingerprint,
        "scope": record.scope, "actor": record.actor, "created_at": record.created_at,
        "proposals": record.proposals, "history": history, "summary": summary, "stale_reasons": stale,
        "source_notice_count": notice_count, "retracted": retracted,
    }


def current_parse(db, document):
    return db.scalar(select(ParseRun.id).join(Document, Document.id == ParseRun.document_id).where(
        Document.project_id == document.project_id, Document.publication_id == document.publication_id,
        ParseRun.state.in_(READABLE_STATES), Document.rights_basis.in_(PROCESSING_RIGHTS),
    ).order_by(Document.created_at.desc(), Document.id.desc(),
               ParseRun.created_at.desc(), ParseRun.id.desc()).limit(1))


def register_evidence_routes(api, session_dependency, owner_dependency, project_scope, lock, source_events):
    DB = Annotated[Session, Depends(session_dependency)]
    Owner = Annotated[str, Depends(owner_dependency)]
    prefix = "/v1/projects/{project_id}/papers/{paper_id}/documents/{document_id}/runs/{run_id}/evidence"

    def resolve(db, actor, project_id, paper_id, document_id, run_id):
        project_scope(db, project_id, actor)
        result = db.execute(select(Document, ParseRun).join(ParseRun, ParseRun.document_id == Document.id).where(
            Document.id == document_id, Document.project_id == project_id, Document.publication_id == paper_id,
            ParseRun.id == run_id, ParseRun.state.in_(READABLE_STATES), Document.rights_basis.in_(PROCESSING_RIGHTS),
        )).one_or_none()
        if result is None:
            raise HTTPException(404, "readable_run_missing")
        document, run = result
        marks = source_snapshot(source_events(db, paper_id))
        return document, run, current_parse(db, document) == run.id, marks

    def stale_reasons(record, current, source_hash):
        reasons = []
        if not current:
            reasons.append("document_or_parse_superseded")
        if record.source_fingerprint != source_hash:
            reasons.append("source_status_changed")
        if record.schema_version != SCHEMA or record.engine != ENGINE:
            reasons.append("schema_or_engine_changed")
        return reasons

    @api.get(prefix)
    def evidence_runs(project_id: str, paper_id: str, document_id: str, run_id: str, actor: Owner, db: DB):
        _, run, current, marks = resolve(db, actor, project_id, paper_id, document_id, run_id)
        source_hash, count, retracted = marks
        rows = db.scalars(select(Extraction).where(Extraction.parse_run_id == run.id)
                          .order_by(Extraction.created_at.desc(), Extraction.id.desc())).all()
        return {
            "current_input": current, "source_notice_count": count, "retracted": retracted,
            "runs": [extraction_view(db, row, stale_reasons(row, current, source_hash), count, retracted) for row in rows],
        }

    @api.post(prefix, status_code=201)
    def extract(project_id: str, paper_id: str, document_id: str, run_id: str, actor: Owner, db: DB):
        lock(db, f"extract:{run_id}")
        document, run, current, marks = resolve(db, actor, project_id, paper_id, document_id, run_id)
        source_hash, count, retracted = marks
        if not current:
            raise HTTPException(409, "extraction_input_superseded")
        record = db.scalar(select(Extraction).where(
            Extraction.parse_run_id == run.id, Extraction.schema_version == SCHEMA, Extraction.engine == ENGINE,
            Extraction.source_fingerprint == source_hash,
        ))
        if record is None:
            pages = {page.number: page for page in db.scalars(select(Page).where(Page.run_id == run.id))}
            ordered = db.scalars(select(Passage).where(Passage.run_id == run.id)
                                 .order_by(Passage.page_number, Passage.start, Passage.id).limit(MAX_INPUT + 1)).all()
            bounded = ordered[:MAX_INPUT]
            valid = [item for item in bounded if item.page_number in pages and verify_anchor(item, pages[item.page_number])]
            unavailable_pages = sum(page.quality != "text" for page in pages.values())
            complete = bool(pages and valid and run.state == "ready" and not unavailable_pages
                            and len(bounded) == len(valid) == len(ordered))
            scope = {
                "page_count": len(pages), "unavailable_pages": unavailable_pages,
                "passage_count": len(valid), "passage_limit": MAX_INPUT,
                "truncated": len(ordered) > MAX_INPUT, "invalid_anchors": len(bounded) - len(valid),
                "complete": complete,
            }
            record = Extraction(parse_run_id=run.id, schema_version=SCHEMA, engine=ENGINE, parser=run.parser,
                                source_fingerprint=source_hash, document_digest=document.digest,
                                input_fingerprint=fingerprint([(row.id, row.digest) for row in valid]),
                                scope=scope, proposals=extract_proposals(valid, not complete), actor=actor)
            db.add(record)
            db.commit()
        return extraction_view(db, record, [], count, retracted)

    @api.post(prefix + "/{extraction_id}/reviews/{field}", status_code=201)
    def review(project_id: str, paper_id: str, document_id: str, run_id: str, extraction_id: str,
               field: FieldName, data: ReviewInput, actor: Owner, db: DB):
        lock(db, f"review:{extraction_id}:{field}")
        _, run, current, marks = resolve(db, actor, project_id, paper_id, document_id, run_id)
        source_hash, count, retracted = marks
        record = db.get(Extraction, extraction_id)
        if record is None or record.parse_run_id != run.id:
            raise HTTPException(404, "extraction_missing")
        if stale_reasons(record, current, source_hash):
            raise HTTPException(409, "extraction_stale")
        if data.outcome == "accepted" and retracted:
            raise HTTPException(409, "source_retracted")
        if data.outcome == "accepted" and count and not data.acknowledge_source_update:
            raise HTTPException(422, "source_update_ack_required")
        latest = db.scalar(select(EvidenceReview.revision).where(
            EvidenceReview.extraction_id == record.id, EvidenceReview.field == field,
        ).order_by(EvidenceReview.revision.desc()).limit(1)) or 0
        if latest != data.expected_revision:
            raise HTTPException(409, "review_revision_conflict")
        rows = {}
        if data.passage_ids:
            pairs = db.execute(select(Passage, Page).join(Page, and_(
                Page.run_id == Passage.run_id, Page.number == Passage.page_number,
            )).where(Passage.run_id == run.id, Passage.id.in_(data.passage_ids)))
            rows = {passage.id: passage for passage, page in pairs if verify_anchor(passage, page)}
        if len(rows) != len(data.passage_ids):
            raise HTTPException(422, "invalid_evidence_anchor")
        ordered = [rows[identifier] for identifier in data.passage_ids]
        failure = validate_review(field, data, ordered, record.scope)
        if failure:
            raise HTTPException(422, failure)
        decision = data.model_dump(exclude={"expected_revision", "passage_ids"})
        decision["evidence"] = [anchor(row) for row in ordered]
        db.add(EvidenceReview(extraction_id=record.id, field=field, revision=latest + 1, decision=decision, actor=actor))
        db.commit()
        return extraction_view(db, record, [], count, retracted)
