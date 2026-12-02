from time import perf_counter
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .comparison import PairInput, current_snapshots, pair_fields, pair_precheck, public_paper, snapshot_key, validate_pair
from .comparison_models import ComparisonReview
from .evidence import PassageId
from .evidence_graph import MAX_DEPTH, MAX_EDGES, MAX_PAPERS, build_graph
from .models import LibraryItem


def review_view(row):
    return {"revision": row.revision, "actor": row.actor, "created_at": row.created_at, **row.decision}


def register_comparison_routes(api, session_dependency, owner_dependency, project_scope, lock,
                               canonical_metadata, observation_events):
    DB = Annotated[Session, Depends(session_dependency)]
    Owner = Annotated[str, Depends(owner_dependency)]
    prefix = "/v1/projects/{project_id}"

    def read_pair(db, project_id, left_id, right_id):
        if left_id == right_id:
            raise HTTPException(422, "choose_distinct_papers")
        ordered = sorted((left_id, right_id))
        active = current_snapshots(db, project_id, ordered, canonical_metadata, observation_events)
        if len(active) != 2:
            raise HTTPException(404, "comparison_paper_missing")
        papers = [active[key] for key in ordered]
        reviews = list(db.scalars(select(ComparisonReview).where(
            ComparisonReview.project_id == project_id, ComparisonReview.left_id == ordered[0],
            ComparisonReview.right_id == ordered[1],
        ).order_by(ComparisonReview.revision.desc()).limit(30)))
        return papers, reviews

    def pair_view(papers, reviews):
        digest = snapshot_key(papers)
        latest = reviews[0] if reviews else None
        current = latest if latest and latest.snapshot == digest else None
        baseline, reasons = pair_precheck(papers)
        return {
            "papers": list(map(public_paper, papers)), "rows": pair_fields(papers), "snapshot": digest,
            "status": current.decision["status"] if current and baseline != "noncomparable" else baseline,
            "precheck": baseline, "reasons": reasons, "latest_revision": latest.revision if latest else 0,
            "current_review": review_view(current) if current else None,
            "history": [{**review_view(row), "superseded": row.snapshot != digest} for row in reviews],
        }

    @api.get(prefix + "/comparison")
    def comparison(project_id: str, left_id: PassageId, right_id: PassageId, actor: Owner, db: DB):
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        project_scope(db, project_id, actor)
        return pair_view(*read_pair(db, project_id, left_id, right_id))

    @api.post(prefix + "/comparison/reviews", status_code=201)
    def review_comparison(project_id: str, data: PairInput, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        if data.left_id >= data.right_id:
            raise HTTPException(422, "comparison_order_mismatch")
        lock(db, f"pair:{project_id}:{data.left_id}:{data.right_id}")
        papers, reviews = read_pair(db, project_id, data.left_id, data.right_id)
        digest = snapshot_key(papers)
        latest = reviews[0].revision if reviews else 0
        if digest != data.snapshot or data.expected_revision != latest:
            raise HTTPException(409, "comparison_revision_conflict")
        error = validate_pair(data, papers)
        if error:
            raise HTTPException(422, error)
        decision = data.model_dump(exclude={"left_id", "right_id", "snapshot", "expected_revision"})
        row = ComparisonReview(project_id=project_id, left_id=data.left_id, right_id=data.right_id,
                               revision=latest + 1, snapshot=digest, decision=decision, actor=actor)
        db.add(row)
        db.commit()
        return pair_view(papers, [row, *reviews])

    @api.get(prefix + "/evidence-graph")
    def graph(project_id: str, actor: Owner, db: DB,
              view: Literal["all", "citations", "people", "topics", "methods", "disputes"] = "all",
              root: PassageId | None = None, depth: Annotated[int, Query(ge=0, le=MAX_DEPTH)] = MAX_DEPTH):
        started = perf_counter()
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        db.execute(text("SET LOCAL statement_timeout = '4s'"))
        project_scope(db, project_id, actor)
        query = select(LibraryItem.publication_id).where(
            LibraryItem.project_id == project_id, LibraryItem.screening != "excluded",
        )
        if root and db.scalar(query.where(LibraryItem.publication_id == root)) is None:
            raise HTTPException(404, "graph_paper_missing")
        ids = list(db.scalars(query.order_by(LibraryItem.bookmarked.desc(), LibraryItem.publication_id).limit(MAX_PAPERS + 1)))
        truncated = len(ids) > MAX_PAPERS
        visible = ids[:MAX_PAPERS]
        if root and root not in visible:
            visible[-1:] = [root]
        papers = current_snapshots(db, project_id, visible, canonical_metadata, observation_events)
        reviews = db.scalars(select(ComparisonReview).where(
            ComparisonReview.project_id == project_id, ComparisonReview.left_id.in_(papers),
            ComparisonReview.right_id.in_(papers),
        ).distinct(ComparisonReview.left_id, ComparisonReview.right_id).order_by(
            ComparisonReview.left_id, ComparisonReview.right_id, ComparisonReview.revision.desc(),
        )).all() if papers else []
        return {**build_graph(papers, reviews, view, root, depth), "project_id": project_id,
                "paper_limit": MAX_PAPERS, "edge_limit": MAX_EDGES, "papers_truncated": truncated,
                "duration_ms": round((perf_counter() - started) * 1000)}
