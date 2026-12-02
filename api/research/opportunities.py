from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from .comparison import current_snapshots, snapshot_key
from .comparison_models import ComparisonReview
from .evidence import FieldName, PassageId, Reason, ShortText, fingerprint
from .search_api import SearchTerm
from .sources import source_link

MAX_SEARCHES = 20
MAX_PROPOSALS = 100
Relation = Literal["context", "different", "overlap"]
Count = Annotated[int, Field(ge=0, le=100_000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceRef(Input):
    paper_id: PassageId
    field: FieldName
    passage_id: PassageId


class ProposalInput(Input):
    title: ShortText
    basis: Literal["reported_limitation", "disagreement", "underexamined_condition", "cross_domain", "method_dataset"]
    question: ShortText
    hypothesis: Reason
    experiment: Reason
    outcome_measure: ShortText
    data_access: Reason
    feasibility_costs: Reason
    limitations: Reason
    evidence: list[EvidenceRef] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def check_references(self):
        if len({(row.paper_id, row.field, row.passage_id) for row in self.evidence}) != len(self.evidence):
            raise ValueError("Duplicate evidence")
        return self


class Scope(Input):
    query: SearchTerm
    year_from: int | None = Field(default=None, ge=1000, le=9999)
    year_to: int | None = Field(default=None, ge=1000, le=9999)
    inclusion: Reason
    coverage_limits: Reason

    @model_validator(mode="after")
    def check_years(self):
        if self.year_from and self.year_to and self.year_from > self.year_to:
            raise ValueError("Invalid publication-year range")
        return self


class LocalSearch(Scope):
    matching: Literal["lexical", "exact"] = "lexical"
    reading_list_id: PassageId | None = None


class PriorWork(Input):
    title: ShortText
    url: ShortText
    relation: Relation
    notes: Reason

    @model_validator(mode="after")
    def check_url(self):
        if not source_link(self.url):
            raise ValueError("Prior work needs a valid HTTP(S) source URL")
        return self


class ManualSearch(Scope):
    database: ShortText
    executed_on: date
    retrieved: Count
    screened: Count
    related: Count
    work: list[PriorWork] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def check_screening(self):
        if self.executed_on > date.today():
            raise ValueError("The search date cannot be in the future")
        if not len(self.work) <= self.related <= self.screened <= self.retrieved:
            raise ValueError("Inconsistent screening counts")
        if len({row.url for row in self.work}) != len(self.work):
            raise ValueError("Duplicate prior work")
        return self


class ScreenedHit(Input):
    passage_id: PassageId
    relation: Literal["context", "different", "overlap", "excluded"]
    notes: Reason


class Screening(Input):
    items: list[ScreenedHit] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def check_unique(self):
        if len({row.passage_id for row in self.items}) != len(self.items):
            raise ValueError("Duplicate screened passage")
        return self


class Rubric(Input):
    relevance: int = Field(ge=0, le=2)
    feasibility: int = Field(ge=0, le=2)
    evidence: int = Field(ge=0, le=2)
    prior_art: int = Field(ge=0, le=2)


class ReviewInput(Input):
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_revision: int = Field(ge=0)
    outcome: Literal["needs_revision", "insufficient_evidence", "prior_art_overlap", "scoped_support"]
    rationale: Reason
    rubric: Rubric
    reviewed_scope: ShortText | None = None
    acknowledge_scope_limits: bool = False


def proposal_evidence(db, project_id, basis, refs, canonical_metadata, observation_events):
    ids = sorted({row["paper_id"] for row in refs})
    papers = current_snapshots(db, project_id, ids, canonical_metadata, observation_events)
    if len(papers) != len(ids):
        return None, []
    evidence = []
    for row in refs:
        field = papers[row["paper_id"]]["fields"].get(row["field"], {})
        if field.get("state") != "accepted" or field.get("attribution") != "author_reported":
            return None, []
        passage = next((p for p in field["evidence"] if p["id"] == row["passage_id"]), None)
        if passage is None:
            return None, []
        evidence.append({**passage, "field": row["field"], "review_id": field["review_id"],
                         "paper_title": papers[row["paper_id"]]["title"], "reviewed_value": field["value"]})
    fields = {row["field"] for row in refs}
    if basis == "reported_limitation" and "limitation" not in fields:
        return None, []
    if basis == "method_dataset" and not {"method", "dataset"} <= fields:
        return None, []
    if basis == "cross_domain" and len(ids) < 2:
        return None, []
    dispute_id = None
    if basis == "disagreement":
        if len(ids) != 2:
            return None, []
        comparison = db.scalar(select(ComparisonReview).where(
            ComparisonReview.project_id == project_id, ComparisonReview.left_id == ids[0],
            ComparisonReview.right_id == ids[1],
        ).order_by(ComparisonReview.revision.desc()).limit(1))
        if not comparison or comparison.snapshot != snapshot_key([papers[key] for key in ids]):
            return None, []
        dispute = comparison.decision.get("disagreement")
        refs_key = {(row["paper_id"], row["passage_id"]) for row in refs}
        if (not dispute or dispute["state"] not in {"candidate", "confirmed"}
                or (ids[0], dispute["left_passage"]) not in refs_key
                or (ids[1], dispute["right_passage"]) not in refs_key):
            return None, []
        dispute_id = comparison.id
    return fingerprint({"papers": snapshot_key([papers[key] for key in ids]), "refs": refs,
                        "disagreement": dispute_id}), evidence


def current_review_snapshot(source, logs):
    return fingerprint({"evidence": source, "searches": [(row.id, row.screening) for row in logs]})


def review_error(data, current_source, logs):
    completed = [log for log in logs if log.screening]
    related = [item for log in completed for item in log.screening["items"]]
    overlap = any(item["relation"] == "overlap" for item in related)
    if data.outcome == "prior_art_overlap" and not overlap:
        return "prior_art_overlap_evidence_required"
    if data.outcome != "scoped_support":
        return None
    if not current_source:
        return "proposal_evidence_superseded"
    if overlap:
        return "overlap_blocks_scoped_support"
    if not data.reviewed_scope or not data.acknowledge_scope_limits or min(data.rubric.model_dump().values()) < 1:
        return "review_scope_rubric_required"
    databases = {log.search["database"].strip().casefold() for log in completed if log.screening["screened"] > 0}
    has_external = any(log.kind == "manual" and log.screening["screened"] > 0 for log in completed)
    related_work = any(item["relation"] in {"context", "different"} for item in related)
    if len(databases) < 2 or not has_external or not related_work:
        return "documented_prior_art_required"
    return None
