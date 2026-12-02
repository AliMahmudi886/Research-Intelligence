"""Scoped snapshots of currently reviewed evidence for comparison and graph views."""

from collections import defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, select

from .document_api import PROCESSING_RIGHTS, READABLE_STATES
from .document_models import Document, Page, ParseRun, Passage
from .evidence import ENGINE, FIELDS, SCHEMA, PassageId, Reason, ShortText, fingerprint, source_snapshot, verify_anchor
from .evidence_models import EvidenceReview, Extraction
from .models import LibraryItem, Observation, Publication
from .search_api import publication_year
from .sources import source_link

DIMENSIONS = ("task", "population", "dataset_version", "split", "metric_definition", "direction", "protocol")
ConditionName = Literal["task", "population", "dataset_version", "split", "metric_definition", "direction", "protocol"]


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: ShortText
    left_passage: PassageId
    right_passage: PassageId


class Disagreement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["candidate", "confirmed", "rejected"]
    proposition: ShortText
    left_passage: PassageId
    right_passage: PassageId
    reasoning: Reason
    confirms_incompatible_claims: bool = False


class PairInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_id: PassageId
    right_id: PassageId
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_revision: int = Field(ge=0)
    status: Literal["unknown", "noncomparable", "comparable", "restricted"]
    rationale: Reason
    restriction: ShortText | None = None
    conditions: dict[ConditionName, Condition] = Field(default_factory=dict)
    disagreement: Disagreement | None = None

    @model_validator(mode="after")
    def check_review(self):
        if self.left_id == self.right_id:
            raise ValueError("Choose different papers")
        if (self.status == "restricted") != bool(self.restriction):
            raise ValueError("Restricted comparison needs a precise restriction")
        return self


def current_snapshots(db, project_id, identifiers, canonical_metadata, observation_events):
    papers = db.scalars(select(Publication).join(LibraryItem, LibraryItem.publication_id == Publication.id).where(
        LibraryItem.project_id == project_id, LibraryItem.screening != "excluded", Publication.id.in_(identifiers),
    )).all()
    ids = [row.id for row in papers]
    if not ids:
        return {}
    observations = defaultdict(list)
    for record in db.scalars(select(Observation).where(Observation.publication_id.in_(ids))
                             .order_by(Observation.checked_at.desc(), Observation.observed_at.desc(), Observation.id)):
        observations[record.publication_id].append(record)
    inputs = {
        document.publication_id: (document, run)
        for document, run in db.execute(select(Document, ParseRun).join(ParseRun, ParseRun.document_id == Document.id).where(
            Document.project_id == project_id, Document.publication_id.in_(ids),
            Document.rights_basis.in_(PROCESSING_RIGHTS), ParseRun.state.in_(READABLE_STATES),
        ).distinct(Document.publication_id).order_by(
            Document.publication_id, Document.created_at.desc(), Document.id.desc(), ParseRun.created_at.desc(), ParseRun.id.desc(),
        ))
    }
    run_ids = [run.id for _, run in inputs.values()]
    extracts = defaultdict(list)
    if run_ids:
        for record in db.scalars(select(Extraction).where(
            Extraction.parse_run_id.in_(run_ids), Extraction.engine == ENGINE, Extraction.schema_version == SCHEMA,
        )):
            extracts[record.parse_run_id].append(record)
    snapshots = {}
    extraction_for = {}
    for paper in papers:
        rows = observations[paper.id]
        fields, provenance, records = canonical_metadata(rows)
        digest, notices, retracted = source_snapshot(observation_events(rows))
        raw_titles = fields.get("title")
        title = next((name for name in raw_titles if isinstance(name, str) and name), None) if isinstance(raw_titles, list) else None
        snapshot = {
            "id": paper.id, "title": title, "doi": paper.doi, "year": publication_year(fields),
            "source_url": source_link(fields.get("URL")), "source_hash": digest, "source_notices": notices,
            "retracted": retracted, "document_id": None, "run_id": None, "extraction_id": None, "fields": {},
            "metadata": fields, "metadata_sources": provenance,
            "observations": {(row.provider, row.provider_id): row for row in records},
        }
        snapshots[paper.id] = snapshot
        if paper.id not in inputs or retracted:
            continue
        document, run = inputs[paper.id]
        snapshot.update(document_id=document.id, run_id=run.id)
        record = next((row for row in extracts[run.id] if row.source_fingerprint == digest), None)
        if record:
            snapshot["extraction_id"] = record.id
            extraction_for[record.id] = snapshot

    if not extraction_for:
        return snapshots
    reviews = db.scalars(select(EvidenceReview).where(EvidenceReview.extraction_id.in_(extraction_for))
                         .distinct(EvidenceReview.extraction_id, EvidenceReview.field)
                         .order_by(EvidenceReview.extraction_id, EvidenceReview.field, EvidenceReview.revision.desc())).all()
    candidates = {item.get("id") for review in reviews for item in review.decision.get("evidence", [])
                  if isinstance(item, dict) and isinstance(item.get("id"), str)}
    anchors = {}
    if candidates:
        for passage, page in db.execute(select(Passage, Page).join(Page, and_(
            Page.run_id == Passage.run_id, Page.number == Passage.page_number,
        )).where(Passage.id.in_(candidates), Passage.run_id.in_(run_ids))):
            if verify_anchor(passage, page):
                anchors[passage.id] = passage
    for row in reviews:
        snapshot = extraction_for[row.extraction_id]
        decision = row.decision
        evidence = []
        for reference in decision.get("evidence", []):
            passage = anchors.get(reference.get("id"))
            if (passage and passage.run_id == snapshot["run_id"] and passage.digest == reference.get("sha256")
                    and passage.excerpt == reference.get("excerpt") and passage.page_number == reference.get("page")):
                evidence.append({"id": passage.id, "page": passage.page_number, "excerpt": passage.excerpt,
                                 "sha256": passage.digest, "paper_id": snapshot["id"], "document_id": snapshot["document_id"],
                                 "run_id": snapshot["run_id"]})
        outcome = decision["outcome"]
        accepted = outcome == "accepted" and bool(evidence) and len(evidence) == len(decision.get("evidence", []))
        snapshot["fields"][row.field] = {
            "state": "unavailable" if outcome == "accepted" and not accepted else outcome,
            "value": decision.get("value") if accepted else None,
            "attribution": decision.get("attribution") if accepted else None,
            "metric": decision.get("metric") if accepted else None,
            "review_id": row.id, "revision": row.revision, "evidence": evidence,
        }
    return snapshots


def snapshot_key(papers):
    return fingerprint([
        (row["id"], row["run_id"], row["extraction_id"], row["source_hash"], row["fields"])
        for row in papers
    ])


def public_paper(snapshot):
    return {key: snapshot[key] for key in ("id", "title", "doi", "year", "source_url", "source_notices", "retracted",
                                          "document_id", "run_id", "extraction_id")}


def pair_fields(papers):
    return [{"field": field, "cells": [item["fields"].get(field, {"state": "unassessed", "evidence": []})
                                      for item in papers]} for field in FIELDS]


def pair_precheck(papers):
    results = [row["fields"].get("metric_result", {}) for row in papers]
    if any(row.get("state") != "accepted" or row.get("attribution") != "author_reported" or not row.get("metric")
           for row in results):
        return "unknown", ["author_reported_metric_missing"]
    metrics = [item["metric"] for item in results]
    if metrics[0]["unit"] != metrics[1]["unit"]:
        return "noncomparable", ["units_differ"]
    if metrics[0]["label"].casefold() != metrics[1]["label"].casefold():
        return "unknown", ["metric_labels_differ"]
    return "unknown", ["comparison_conditions_need_review"]


def reviewed_anchors(paper):
    return {item["id"]: item for field in paper["fields"].values() if field["state"] == "accepted"
            for item in field["evidence"]}


def validate_pair(data, papers):
    result, reasons = pair_precheck(papers)
    left, right = map(reviewed_anchors, papers)
    if data.status in {"comparable", "restricted"}:
        if result == "noncomparable" or reasons != ["comparison_conditions_need_review"]:
            return "metric_pair_unverified"
        if (set(data.conditions) != set(DIMENSIONS)
                or len({condition.quote.casefold() for condition in data.conditions.values()}) != len(DIMENSIONS)):
            return "comparison_dimensions_required"
    for name, condition in data.conditions.items():
        first, second = left.get(condition.left_passage), right.get(condition.right_passage)
        if not first or not second or not all(condition.quote in anchor["excerpt"] for anchor in (first, second)):
            return "comparison_condition_unverified"
        if name == "direction" and condition.quote.casefold() not in {"higher is better", "lower is better"}:
            return "metric_direction_unverified"
    dispute = data.disagreement
    if dispute:
        first, second = left.get(dispute.left_passage), right.get(dispute.right_passage)
        if not first or not second or first["excerpt"] == second["excerpt"]:
            return "disagreement_evidence_required"
        if dispute.state == "confirmed" and (data.status != "comparable" or not dispute.confirms_incompatible_claims):
            return "contradiction_requires_comparable_review"
    return None
