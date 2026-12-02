"""Project-scoped lexical retrieval with source-verifiable, extractive responses."""

import re
from collections import defaultdict
from time import perf_counter
from typing import Annotated, Literal

from fastapi import Depends, HTTPException
from psycopg.errors import QueryCanceled
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import func, literal_column, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from .document_api import PROCESSING_RIGHTS, READABLE_STATES
from .document_models import Document, Page, ParseRun, Passage
from .evidence import PassageId, source_snapshot, verify_anchor
from .models import LibraryItem, ListItem, Observation, Publication, ReadingList
from .search_models import SearchTrace
from .sources import source_link

ENGINE = "postgres-english-cover-density-v1"
RETURN_LIMIT = 10
CANDIDATE_LIMIT = 40
ENGLISH = literal_column("'english'::regconfig")
QUESTION_START = re.compile(
    r"^(?:what (?:is|are|was|were)|which|show me|find passages (?:about|on))\s+", re.I,
)

UNSUPPORTED_QUESTION = re.compile(
    r"^(?:why\b|(?:compare|rank)\b|(?:do|does|did|can)\s+.+\bcaus(?:e|ed|es)\b|"
    r"which\b.+\b(?:best|better|most effective)\b)", re.I,
)

SearchTerm = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["search", "answer"] = "search"
    terms: list[SearchTerm] = Field(min_length=1, max_length=4)
    matching: Literal["lexical", "exact"] = "lexical"
    reading_list_id: PassageId | None = None
    year_from: int | None = Field(default=None, ge=1000, le=9999)
    year_to: int | None = Field(default=None, ge=1000, le=9999)

    @field_validator("terms")
    @classmethod
    def printable_terms(cls, terms):
        if any(ord(character) < 32 or ord(character) == 127 for term in terms for character in term):
            raise ValueError("Queries cannot contain control characters")
        return terms

    @model_validator(mode="after")
    def check_request(self):
        if self.mode == "search" and len(self.terms) != 1:
            raise ValueError("Search accepts one query")
        if self.year_from and self.year_to and self.year_from > self.year_to:
            raise ValueError("Invalid publication-year range")
        return self


def publication_year(fields):
    published = fields.get("published")
    parts = published.get("date-parts") if isinstance(published, dict) else None
    if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
        year = parts[0][0]
        if type(year) is int and 1000 <= year <= 9999:
            return year
    return None


def scope_for(db, project_id, data, canonical_metadata, observation_events):
    reading_list = None
    items = select(Publication).join(LibraryItem, LibraryItem.publication_id == Publication.id).where(
        LibraryItem.project_id == project_id, LibraryItem.screening != "excluded",
    ).order_by(Publication.id)
    if data.reading_list_id:
        reading_list = db.scalar(select(ReadingList).where(
            ReadingList.id == data.reading_list_id, ReadingList.project_id == project_id,
        ))
        if reading_list is None:
            raise HTTPException(404, "list_missing")
        items = items.join(ListItem, (ListItem.publication_id == Publication.id)
                           & (ListItem.project_id == project_id) & (ListItem.list_id == reading_list.id))

    papers = db.scalars(items).all()
    ids = [row.id for row in papers]
    grouped = defaultdict(list)
    if ids:
        for record in db.scalars(select(Observation).where(Observation.publication_id.in_(ids))
                                 .order_by(Observation.checked_at.desc(), Observation.observed_at.desc(), Observation.id)):
            grouped[record.publication_id].append(record)
    eligible = {}
    notice_excluded = 0
    unknown_year_excluded = 0
    selected = 0
    for paper in papers:
        records = grouped[paper.id]
        fields, _, _ = canonical_metadata(records)
        year = publication_year(fields)
        if data.year_from or data.year_to:
            if year is None:
                unknown_year_excluded += 1
                continue
            if (data.year_from and year < data.year_from) or (data.year_to and year > data.year_to):
                continue
        selected += 1
        _, notices, _ = source_snapshot(observation_events(records))
        if notices:
            notice_excluded += 1
            continue
        raw_title = fields.get("title")
        title = raw_title[0] if isinstance(raw_title, list) and raw_title and isinstance(raw_title[0], str) else None
        eligible[paper.id] = {"title": title, "doi": paper.doi, "source_url": source_link(fields.get("URL")), "year": year}

    runs = {}
    metadata_only = unavailable = partial = 0
    if eligible:
        with_documents = set(db.scalars(select(Document.publication_id).where(
            Document.project_id == project_id, Document.publication_id.in_(eligible),
        ).distinct()))
        current = db.execute(select(Document, ParseRun).join(ParseRun, ParseRun.document_id == Document.id).where(
            Document.project_id == project_id, Document.publication_id.in_(eligible), ParseRun.state.in_(READABLE_STATES),
            Document.rights_basis.in_(PROCESSING_RIGHTS),
        ).distinct(Document.publication_id).order_by(
            Document.publication_id, Document.created_at.desc(), Document.id.desc(),
            ParseRun.created_at.desc(), ParseRun.id.desc(),
        ))
        for document, run in current:
            partial += run.state == "partial"
            runs[run.id] = (document, eligible[document.publication_id])
        metadata_only = len(eligible) - len(with_documents)
        unavailable = len(with_documents) - len(runs)
    scope = {
        "project_id": project_id, "reading_list_id": data.reading_list_id,
        "reading_list_name": reading_list.name if reading_list else None,
        "year_from": data.year_from, "year_to": data.year_to,
        "selected_papers": selected, "searchable_papers": len(runs), "partially_parsed_papers": partial,
        "metadata_only_papers": metadata_only, "unavailable_papers": unavailable,
        "source_notice_excluded": notice_excluded, "unknown_year_excluded": unknown_year_excluded,
    }
    return scope, runs


def matching_passages(db, term, data, runs):
    if data.mode == "answer" and UNSUPPORTED_QUESTION.search(term):
        return [], "unsupported_question", 0
    if not runs:
        return [], "no_searchable_documents", 0
    if data.matching == "lexical":
        query_text = QUESTION_START.sub("", term).strip() if data.mode == "answer" else term
        query = func.plainto_tsquery(ENGLISH, query_text)
        if db.scalar(select(func.numnode(query))) == 0:
            return [], "no_indexable_terms", 0
        vector = func.to_tsvector(ENGLISH, Passage.excerpt)
        matches = vector.bool_op("@@")(query)
        score = func.ts_rank_cd(vector, query, 32)
    else:
        matches = func.strpos(func.lower(Passage.excerpt), func.lower(term)) > 0
        score = literal_column("1.0")

    score = score.label("score")
    candidates = db.execute(select(Passage, Page, score).join(
        Page, (Page.run_id == Passage.run_id) & (Page.number == Passage.page_number),
    ).where(
        Passage.run_id.in_(runs), matches,
    ).order_by(score.desc(), Passage.run_id, Passage.page_number, Passage.start, Passage.id).limit(CANDIDATE_LIMIT))
    hits = []
    dropped = 0
    for passage, page, rank in candidates:
        if not verify_anchor(passage, page):
            dropped += 1
            continue
        document, paper = runs[passage.run_id]
        hits.append({
            **paper, "paper_id": document.publication_id, "document_id": document.id,
            "parse_run_id": passage.run_id, "passage_id": passage.id, "page": passage.page_number,
            "excerpt": passage.excerpt, "sha256": passage.digest, "page_quality": page.quality,
            "source_tier": "full_text", "rank": float(rank),
        })
        if len(hits) >= RETURN_LIMIT:
            break
    if hits:
        return hits, None, dropped
    return [], "no_verified_passages" if dropped else "no_matches", dropped


def trace_view(record):
    return {
        "id": record.id, "engine": record.engine, "mode": record.mode, "outcome": record.outcome,
        "scope": record.scope, "results": record.results, "duration_ms": record.duration_ms,
        "created_at": record.created_at,
    }


def register_search_routes(api, session_dependency, owner_dependency, project_scope, canonical_metadata, observation_events):
    DB = Annotated[Session, Depends(session_dependency)]
    Owner = Annotated[str, Depends(owner_dependency)]
    prefix = "/v1/projects/{project_id}/research-search"

    @api.post(prefix)
    def research_search(project_id: str, data: SearchInput, actor: Owner, db: DB):
        started = perf_counter()
        # A single snapshot keeps filters, source notices, and ranking aligned
        # while a worker finishes a parse or a provider notice is saved.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        db.execute(text("SET LOCAL statement_timeout = '4s'"))
        project_scope(db, project_id, actor)
        try:
            scope, runs = scope_for(db, project_id, data, canonical_metadata, observation_events)
            parts = []
            for term in data.terms:
                hits, reason, dropped = matching_passages(db, term, data, runs)
                parts.append({
                    "status": "matching_passages" if hits else "insufficient_evidence",
                    "reason": reason, "invalid_anchors_skipped": dropped, "hits": hits,
                })
        except OperationalError as error:
            if isinstance(error.orig, QueryCanceled):
                raise HTTPException(503, "research_search_timeout") from None
            raise
        found = sum(part["status"] == "matching_passages" for part in parts)
        overall = ("insufficient_evidence" if not found else
                   "partial_evidence" if found < len(parts) else "matching_passages")
        entries = [
            {"status": part["status"], "reason": part["reason"],
             "invalid_anchors_skipped": part["invalid_anchors_skipped"],
             "passage_ids": [hit["passage_id"] for hit in part["hits"]]}
            for part in parts
        ]
        record = SearchTrace(project_id=project_id, actor=actor, mode=data.mode, engine=ENGINE, outcome=overall,
                             scope={**scope, "matching": data.matching, "eligible_run_ids": sorted(runs)}, results=entries,
                             duration_ms=round((perf_counter() - started) * 1000))
        db.add(record)
        db.flush()
        trace = trace_view(record)
        db.commit()
        return {"trace": trace, "parts": parts}

    @api.get(prefix + "/traces/{trace_id}")
    def research_trace(project_id: str, trace_id: str, actor: Owner, db: DB):
        project_scope(db, project_id, actor)
        record = db.scalar(select(SearchTrace).where(
            SearchTrace.id == trace_id, SearchTrace.project_id == project_id, SearchTrace.actor == actor,
        ))
        if record is None:
            raise HTTPException(404, "trace_missing")
        return trace_view(record)
