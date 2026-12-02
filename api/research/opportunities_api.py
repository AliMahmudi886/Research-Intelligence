from datetime import date
from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from .comparison import current_snapshots
from .document_models import Page, Passage
from .evidence import PassageId, fingerprint, verify_anchor
from .opportunities import (
    MAX_PROPOSALS, MAX_SEARCHES, LocalSearch, ManualSearch, ProposalInput, ReviewInput, Screening,
    current_review_snapshot, proposal_evidence, review_error,
)
from .opportunity_models import Opportunity, OpportunityReview, PriorArtSearch
from .search_api import SearchInput, matching_passages, scope_for

LOCAL_DATABASE = "Project PDF index"


def register_opportunity_routes(api, session_dependency, owner_dependency, project_scope, lock,
                                canonical_metadata, observation_events):
    DB = Annotated[Session, Depends(session_dependency)]
    Owner = Annotated[str, Depends(owner_dependency)]
    prefix = "/v1/projects/{project_id}/opportunities"

    def resolve(db, project_id, item_id, actor, writing=False):
        project_scope(db, project_id, actor)
        if writing:
            lock(db, f"opportunity:{project_id}:{item_id}")
        item = db.scalar(select(Opportunity).where(
            Opportunity.id == item_id, Opportunity.project_id == project_id,
        ))
        if item is None:
            raise HTTPException(404, "opportunity_missing")
        return item

    def evidence_for(db, item):
        return proposal_evidence(
            db, item.project_id, item.proposal["basis"], item.proposal["evidence"], canonical_metadata, observation_events,
        )

    def logs_for(db, item):
        return db.scalars(select(PriorArtSearch).where(PriorArtSearch.opportunity_id == item.id)
                          .order_by(PriorArtSearch.created_at, PriorArtSearch.id)).all()

    def candidates_for(db, project_id, logs):
        refs = {hit["passage_id"]: hit for row in logs if row.kind == "local" for hit in row.search["candidates"]}
        if not refs:
            return {}
        papers = current_snapshots(db, project_id, {hit["paper_id"] for hit in refs.values()},
                                   canonical_metadata, observation_events)
        valid = {}
        pairs = db.execute(select(Passage, Page).join(Page, and_(
            Page.run_id == Passage.run_id, Page.number == Passage.page_number,
        )).where(Passage.id.in_(refs)))
        for passage, page in pairs:
            hit = refs[passage.id]
            paper = papers.get(hit["paper_id"])
            if (paper and not paper["source_notices"] and paper["run_id"] == passage.run_id == hit["run_id"]
                    and hit["sha256"] == passage.digest and verify_anchor(passage, page)):
                valid[passage.id] = {**hit, "excerpt": passage.excerpt, "title": paper["title"], "page": passage.page_number}
        return valid

    def context(db, item):
        source, passages = evidence_for(db, item)
        fresh = source is not None and source == item.source_snapshot
        logs = logs_for(db, item)
        candidates = candidates_for(db, item.project_id, logs)
        usability = {
            row.id: not row.screening or row.kind != "local" or
            all(ref["passage_id"] in candidates for ref in row.screening["items"])
            for row in logs
        }
        active_logs = [row for row in logs if usability[row.id]]
        digest = fingerprint({
            "review": current_review_snapshot(source, logs),
            "usable": usability,
        })
        return fresh, passages if fresh else [], logs, candidates, usability, active_logs, digest

    def detail(db, item, state):
        fresh, passages, logs, candidates, usability, _, digest = state
        reviews = db.scalars(select(OpportunityReview).where(OpportunityReview.opportunity_id == item.id)
                             .order_by(OpportunityReview.revision.desc()).limit(30)).all()
        history = [{**row.decision, "revision": row.revision, "actor": row.actor, "created_at": row.created_at,
                    "superseded": row.snapshot != digest} for row in reviews]
        current = history[0] if history and not history[0]["superseded"] else None
        return {
            "id": item.id, "proposal": item.proposal, "created_at": item.created_at, "evidence": passages,
            "evidence_current": fresh, "snapshot": digest, "latest_revision": reviews[0].revision if reviews else 0,
            "current_review": current, "history": history,
            "novelty_state": current["outcome"] if current and current["outcome"] in {"prior_art_overlap", "scoped_support"}
                             else "unverified",
            "searches": [{
                "id": row.id, "kind": row.kind, "created_at": row.created_at, "usable": usability[row.id],
                "search": {k: v for k, v in row.search.items() if k != "candidates"},
                "screening": row.screening,
                "candidates": [candidates[ref["passage_id"]] for ref in row.search.get("candidates", [])
                               if ref["passage_id"] in candidates],
            } for row in logs],
        }

    def check_capacity(db, item):
        count = db.scalar(select(func.count()).select_from(PriorArtSearch).where(PriorArtSearch.opportunity_id == item.id))
        if count >= MAX_SEARCHES:
            raise HTTPException(409, "prior_art_log_limit")

    @api.get(prefix)
    def list_proposals(project_id: str, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        items = db.scalars(select(Opportunity).where(Opportunity.project_id == project_id)
                          .order_by(Opportunity.created_at.desc(), Opportunity.id.desc()).limit(MAX_PROPOSALS)).all()
        return [{"id": item.id, "title": item.proposal["title"], "basis": item.proposal["basis"],
                 "created_at": item.created_at} for item in items]

    @api.get(prefix + "/evidence-options")
    def evidence_options(project_id: str, paper_id: PassageId, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        paper = current_snapshots(db, project_id, [paper_id], canonical_metadata, observation_events).get(paper_id)
        if not paper:
            raise HTTPException(404, "comparison_paper_missing")
        return [{"paper_id": paper_id, "field": field, "passage_id": anchor["id"],
                 "page": anchor["page"], "excerpt": anchor["excerpt"]}
                for field, decision in paper["fields"].items()
                if decision["state"] == "accepted" and decision["attribution"] == "author_reported"
                for anchor in decision["evidence"]]

    @api.post(prefix, status_code=201)
    def create_proposal(project_id: str, data: ProposalInput, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        lock(db, f"opportunities:{project_id}")
        count = db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.project_id == project_id))
        if count >= MAX_PROPOSALS:
            raise HTTPException(409, "opportunity_limit")
        payload = data.model_dump()
        snapshot, _ = proposal_evidence(db, project_id, payload["basis"], payload["evidence"],
                                        canonical_metadata, observation_events)
        if not snapshot:
            raise HTTPException(422, "proposal_reviewed_evidence_required")
        item = Opportunity(project_id=project_id, actor=actor, proposal=payload, source_snapshot=snapshot)
        db.add(item)
        db.commit()
        return detail(db, item, context(db, item))

    @api.get(prefix + "/{item_id}")
    def get_proposal(project_id: str, item_id: PassageId, actor: Owner, db: DB):
        item = resolve(db, project_id, item_id, actor)
        return detail(db, item, context(db, item))

    @api.post(prefix + "/{item_id}/searches/manual", status_code=201)
    def manual_search(project_id: str, item_id: PassageId, data: ManualSearch, actor: Owner, db: DB):
        item = resolve(db, project_id, item_id, actor, writing=True)
        check_capacity(db, item)
        if data.database.casefold() == LOCAL_DATABASE.casefold():
            raise HTTPException(422, "manual_database_required")
        search = data.model_dump(mode="json", exclude={"retrieved", "screened", "related", "work"})
        search["retrieved"] = data.retrieved
        screen = {"screened": data.screened, "related": data.related,
                  "items": [work.model_dump() for work in data.work]}
        db.add(PriorArtSearch(opportunity_id=item.id, actor=actor, kind="manual", search=search, screening=screen))
        db.commit()
        return detail(db, item, context(db, item))

    @api.post(prefix + "/{item_id}/searches/local", status_code=201)
    def local_search(project_id: str, item_id: PassageId, data: LocalSearch, actor: Owner, db: DB):
        item = resolve(db, project_id, item_id, actor, writing=True)
        check_capacity(db, item)
        try:
            search_input = SearchInput(terms=[data.query], matching=data.matching, reading_list_id=data.reading_list_id,
                                       year_from=data.year_from, year_to=data.year_to)
        except ValueError:
            raise HTTPException(422, "invalid_search_query") from None
        scope, runs = scope_for(db, project_id, search_input, canonical_metadata, observation_events)
        hits, reason, dropped = matching_passages(db, data.query, search_input, runs)
        search = {**data.model_dump(), "database": LOCAL_DATABASE, "executed_on": date.today().isoformat(),
                  "retrieved": len(hits), "scope": scope, "reason": reason, "invalid_anchors_skipped": dropped,
                  "candidates": [{"passage_id": hit["passage_id"], "paper_id": hit["paper_id"],
                                  "document_id": hit["document_id"], "run_id": hit["parse_run_id"],
                                  "sha256": hit["sha256"]} for hit in hits]}
        db.add(PriorArtSearch(opportunity_id=item.id, actor=actor, kind="local", search=search, screening=None))
        db.commit()
        return detail(db, item, context(db, item))

    @api.post(prefix + "/{item_id}/searches/{search_id}/screen", status_code=201)
    def screen_search(project_id: str, item_id: PassageId, search_id: PassageId,
                      data: Screening, actor: Owner, db: DB):
        item = resolve(db, project_id, item_id, actor, writing=True)
        row = db.scalar(select(PriorArtSearch).where(
            PriorArtSearch.id == search_id, PriorArtSearch.opportunity_id == item.id, PriorArtSearch.kind == "local",
        ))
        if not row:
            raise HTTPException(404, "prior_art_search_missing")
        if row.screening is not None:
            raise HTTPException(409, "prior_art_already_screened")
        valid = candidates_for(db, project_id, [row])
        if any(entry.passage_id not in valid for entry in data.items):
            raise HTTPException(422, "prior_art_candidate_unavailable")
        row.screening = {"screened": len(data.items),
                         "related": sum(entry.relation != "excluded" for entry in data.items),
                         "items": [entry.model_dump() for entry in data.items]}
        db.commit()
        return detail(db, item, context(db, item))

    @api.post(prefix + "/{item_id}/reviews", status_code=201)
    def review_proposal(project_id: str, item_id: PassageId, data: ReviewInput, actor: Owner, db: DB):
        item = resolve(db, project_id, item_id, actor, writing=True)
        state = context(db, item)
        fresh, _, _, _, _, active_logs, digest = state
        last = db.scalar(select(func.max(OpportunityReview.revision)).where(
            OpportunityReview.opportunity_id == item.id,
        )) or 0
        if data.snapshot != digest or data.expected_revision != last:
            raise HTTPException(409, "opportunity_review_conflict")
        error = review_error(data, fresh, active_logs)
        if error:
            raise HTTPException(422, error)
        decision = data.model_dump(exclude={"snapshot", "expected_revision"})
        db.add(OpportunityReview(opportunity_id=item.id, actor=actor, revision=last + 1,
                                 snapshot=digest, decision=decision))
        db.commit()
        return detail(db, item, context(db, item))
