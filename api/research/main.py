import os
from collections.abc import Iterator
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, StringConstraints
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from .document_api import register_document_routes
from .evidence_api import register_evidence_routes
from .search_api import register_search_routes
from .comparison_api import register_comparison_routes
from .opportunities_api import register_opportunity_routes
from .workspace_api import register_workspace_routes
from .models import LibraryItem, ListItem, Observation, Project, Publication, ReadingList, utc_now
from .sources import Crossref, SourceError, load_manifest

api = FastAPI(title="Research Intelligence", version="0.10.0", docs_url=None, redoc_url=None)
app = api
owner_secret = os.environ["RESEARCH_OWNER_SECRET"]
if len(owner_secret) < 32:
    raise RuntimeError("RESEARCH_OWNER_SECRET must contain at least 32 characters")
origin = os.environ.get("RESEARCH_ORIGIN", "http://127.0.0.1:8766")
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
session_signer = URLSafeTimedSerializer(owner_secret, salt="research-session")
cursor_signer = URLSafeTimedSerializer(owner_secret, salt="crossref-pagination")
crossref = Crossref()
manifest = {record.provider_id: record for record in load_manifest(Path(__file__).with_name("acl_seed.json"))}
session_age = 8 * 60 * 60


def session() -> Iterator[Session]:
    with Session(engine) as db:
        yield db


DB = Annotated[Session, Depends(session)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Login(BaseModel):
    secret: Annotated[str, StringConstraints(min_length=1, max_length=512)]


class ProjectInput(BaseModel):
    name: Name
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    criteria: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ImportInput(BaseModel):
    provider: Literal["crossref", "acl_manifest"]
    provider_id: Annotated[str, StringConstraints(min_length=1, max_length=550)]


class LibraryUpdate(BaseModel):
    bookmarked: bool
    screening: Literal["pending", "included", "excluded"]


class ListInput(BaseModel):
    name: Name


@api.middleware("http")
async def local_origin(request: Request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.headers.get("origin") != origin:
        response = Response(status_code=403)
    else:
        response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def owner(request: Request):
    token = request.cookies.get("research_session", "")
    try:
        if session_signer.loads(token, max_age=session_age) == "local-owner":
            return "local-owner"
    except BadSignature:
        pass
    raise HTTPException(401, "session_required")


Owner = Annotated[str, Depends(owner)]


def scoped_project(db, project_id, actor):
    project = db.scalar(select(Project).where(Project.id == project_id, Project.owner == actor))
    if project is None:
        raise HTTPException(404, "project_missing")
    return project


def project_view(project):
    return {"id": project.id, "name": project.name, "question": project.question, "criteria": project.criteria}


def source_view(record, checked=None):
    return {**record.model_dump(), "checked_at": checked, "access_state": "metadata_only"}


def source_failure(error):
    status = {
        "invalid_doi": 422, "invalid_query": 422, "missing": 404, "throttled": 429,
        "forbidden": 502, "malformed": 502, "timeout": 504, "unavailable": 503,
    }[error.code]
    headers = {"Retry-After": str(error.retry_after)} if error.retry_after else None
    raise HTTPException(status, {"provider": "crossref", "code": error.code, "retry_after": error.retry_after}, headers)


def library_item(db, project_id, publication_id):
    item = db.get(LibraryItem, (project_id, publication_id))
    if item is None:
        raise HTTPException(404, "paper_missing")
    return item


def publication_observations(db, publication_id):
    return db.scalars(select(Observation).where(
        Observation.publication_id == publication_id
    ).order_by(Observation.checked_at.desc(), Observation.observed_at.desc(), Observation.id)).all()


def observation_events(rows):
    flags = []
    for row in rows:
        updates = row.fields.get("updates") if row.provider == "crossref_updates" else row.fields.get("update-to")
        if isinstance(updates, list):
            flags.extend({"provider": row.provider, "checked_at": row.checked_at, "event": event} for event in updates)
    return flags


def evidence_source_events(db, publication_id):
    # A provider omitting a previously observed notice cannot reactivate
    # earlier reviewed evidence. Historical notices remain in scope.
    return observation_events(publication_observations(db, publication_id))


def canonical_metadata(rows):
    current = {}
    for row in rows:
        current.setdefault((row.provider, row.provider_id), row)
    preferred = sorted(current.values(), key=lambda row: row.provider != "crossref")
    fields = {}
    provenance = {}
    for row in preferred:
        for path, value in row.fields.items():
            if row.provider != "crossref_updates" and path not in fields and value not in (None, "", [], {}):
                fields[path] = value
                provenance[path] = {"provider": row.provider, "provider_id": row.provider_id, "path": path}
    return fields, provenance, preferred


def paper_view(db, item):
    publication = db.get(Publication, item.publication_id)
    rows = publication_observations(db, publication.id)
    fields, provenance, preferred = canonical_metadata(rows)
    flags = observation_events(preferred)
    return {
        "id": item.publication_id, "doi": publication.doi, "kind": publication.kind,
        "access_state": item.access_state, "rights_basis": item.rights_basis,
        "bookmarked": item.bookmarked, "screening": item.screening,
        "fields": fields, "provenance": provenance, "source_update_events": flags,
        "sources": [{"provider": r.provider, "provider_id": r.provider_id, "fields": r.fields,
                     "observed_at": r.observed_at, "checked_at": r.checked_at, "digest": r.digest}
                    for r in rows],
    }


def save_observation(db, publication, record, checked):
    digest = record.digest()
    observation = db.scalar(select(Observation).where(
        Observation.provider == record.provider, Observation.provider_id == record.provider_id,
        Observation.digest == digest,
    ))
    if observation:
        if observation.publication_id != publication.id:
            raise HTTPException(409, "source_identity_conflict")
        db.query(Observation).filter(Observation.id == observation.id, Observation.checked_at < checked).update(
            {Observation.checked_at: checked}, synchronize_session=False,
        )
    else:
        db.add(Observation(
            publication_id=publication.id, provider=record.provider, provider_id=record.provider_id,
            digest=digest, fields=record.fields, observed_at=checked, checked_at=checked,
        ))


def lock_identity(db, identity):
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": identity})


@api.get("/v1/openapi.json", include_in_schema=False)
def versioned_openapi():
    return api.openapi()


@api.get("/v1/health")
def health(db: DB):
    db.execute(text("SELECT 1"))
    return {"status": "ready", "phase": 10}


@api.post("/v1/session")
def login(data: Login, response: Response):
    if not compare_digest(data.secret.encode(), owner_secret.encode()):
        raise HTTPException(401, "invalid_secret")
    response.set_cookie("research_session", session_signer.dumps("local-owner"),
                        max_age=session_age, httponly=True, samesite="strict", secure=origin.startswith("https:"))
    return {"authenticated": True}


@api.delete("/v1/session")
def logout(response: Response):
    response.delete_cookie("research_session", httponly=True, samesite="strict", secure=origin.startswith("https:"))
    return {"authenticated": False}


@api.get("/v1/projects")
def projects(actor: Owner, db: DB):
    return [project_view(p) for p in db.scalars(select(Project).where(
        Project.owner == actor).order_by(Project.name, Project.id))]


@api.post("/v1/projects", status_code=201)
def create_project(data: ProjectInput, actor: Owner, db: DB):
    project = Project(owner=actor, **data.model_dump())
    db.add(project)
    db.commit()
    return project_view(project)


@api.put("/v1/projects/{project_id}")
def edit_project(project_id: str, data: ProjectInput, actor: Owner, db: DB):
    project = scoped_project(db, project_id, actor)
    project.name, project.question, project.criteria = data.name, data.question, data.criteria
    db.commit()
    return project_view(project)


@api.get("/v1/discovery/acl")
def acl_candidates(actor: Owner):
    return [source_view(record) for record in manifest.values()]


@api.get("/v1/discovery/doi")
def lookup(actor: Owner, doi: Annotated[str, Query(max_length=550)]):
    try:
        record, checked = crossref.lookup(doi)
    except SourceError as exc:
        source_failure(exc)
    return source_view(record, checked)


@api.get("/v1/discovery/search")
def search(actor: Owner, q: Annotated[str, Query(min_length=2, max_length=250)],
           cursor: Annotated[str | None, Query(max_length=12000)] = None):
    provider_cursor = "*"
    if cursor:
        try:
            payload = cursor_signer.loads(cursor, max_age=180)
            if payload["query"] != q or payload["actor"] != actor:
                raise ValueError("Cursor scope mismatch")
            provider_cursor = payload["cursor"]
        except (BadSignature, KeyError, ValueError):
            raise HTTPException(422, "invalid_cursor") from None
    try:
        records, following, checked, partial = crossref.search(q, provider_cursor)
    except SourceError as exc:
        source_failure(exc)
    token = cursor_signer.dumps({"query": q, "actor": actor, "cursor": following}) if following else None
    return {"items": [source_view(r, checked) for r in records], "next_cursor": token,
            "provider": "crossref", "status": "partial" if partial else "ok", "checked_at": checked}


@api.get("/v1/projects/{project_id}/papers")
def library(project_id: str, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    items = db.scalars(select(LibraryItem).where(LibraryItem.project_id == project_id)
                       .order_by(LibraryItem.bookmarked.desc(), LibraryItem.publication_id))
    return [paper_view(db, item) for item in items]


@api.post("/v1/projects/{project_id}/papers")
def import_paper(project_id: str, data: ImportInput, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    if data.provider == "acl_manifest":
        record = manifest.get(data.provider_id)
        if record is None:
            raise HTTPException(404, "candidate_missing")
        checked = utc_now()
    else:
        try:
            record, checked = crossref.lookup(data.provider_id)
        except SourceError as exc:
            source_failure(exc)
    lock_identity(db, f"{record.provider}:{record.provider_id}")
    identity = f"doi:{record.doi}:{record.kind}" if record.doi and record.kind != "other" else f"{record.provider}:{record.provider_id}"
    if identity != f"{record.provider}:{record.provider_id}":
        lock_identity(db, identity)
    publication = db.scalar(select(Publication).where(Publication.identity == identity))
    prior_publication_id = db.scalar(select(Observation.publication_id).where(
        Observation.provider == record.provider, Observation.provider_id == record.provider_id
    ).limit(1))
    if prior_publication_id and (publication is None or publication.id != prior_publication_id):
        raise HTTPException(409, "source_version_review_required")
    if publication is None:
        publication = Publication(identity=identity, doi=record.doi, kind=record.kind)
        db.add(publication)
        db.flush()
    save_observation(db, publication, record, checked)
    item = db.get(LibraryItem, (project_id, publication.id))
    if item is None:
        item = LibraryItem(project_id=project_id, publication_id=publication.id)
        db.add(item)
    db.commit()
    return paper_view(db, item)


@api.get("/v1/projects/{project_id}/papers/{paper_id}")
def detail(project_id: str, paper_id: str, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    return paper_view(db, library_item(db, project_id, paper_id))


@api.post("/v1/projects/{project_id}/papers/{paper_id}/refresh")
def refresh(project_id: str, paper_id: str, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    item = library_item(db, project_id, paper_id)
    publication = db.get(Publication, paper_id)
    if not publication.doi:
        raise HTTPException(409, "doi_missing")
    try:
        record, checked = crossref.lookup(publication.doi, refresh=True)
    except SourceError as exc:
        source_failure(exc)
    if publication.kind != record.kind:
        raise HTTPException(409, "source_version_review_required")
    lock_identity(db, f"crossref:{record.provider_id}")
    save_observation(db, publication, record, checked)
    try:
        updates, update_checked = crossref.updates(publication.doi)
    except SourceError as exc:
        db.commit()
        return {**paper_view(db, item), "refresh_status": "partial", "update_error": exc.code}
    save_observation(db, publication, updates, update_checked)
    db.commit()
    return {**paper_view(db, item), "refresh_status": "ok"}


@api.patch("/v1/projects/{project_id}/papers/{paper_id}")
def update_paper(project_id: str, paper_id: str, data: LibraryUpdate, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    item = library_item(db, project_id, paper_id)
    item.bookmarked, item.screening = data.bookmarked, data.screening
    db.commit()
    return paper_view(db, item)


@api.get("/v1/projects/{project_id}/lists")
def lists(project_id: str, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    rows = db.scalars(select(ReadingList).where(ReadingList.project_id == project_id).order_by(ReadingList.name))
    return [{"id": row.id, "name": row.name, "papers": list(db.scalars(
        select(ListItem.publication_id).where(ListItem.project_id == project_id, ListItem.list_id == row.id)
    ))} for row in rows]


@api.post("/v1/projects/{project_id}/lists", status_code=201)
def create_list(project_id: str, data: ListInput, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    lock_identity(db, f"list:{project_id}:{data.name}")
    row = db.scalar(select(ReadingList).where(ReadingList.project_id == project_id, ReadingList.name == data.name))
    if row is None:
        row = ReadingList(project_id=project_id, name=data.name)
        db.add(row)
        db.commit()
    return {"id": row.id, "name": row.name}


@api.put("/v1/projects/{project_id}/lists/{list_id}/papers/{paper_id}")
def add_to_list(project_id: str, list_id: str, paper_id: str, actor: Owner, db: DB):
    scoped_project(db, project_id, actor)
    row = db.get(ReadingList, list_id)
    if row is None or row.project_id != project_id:
        raise HTTPException(404, "list_missing")
    library_item(db, project_id, paper_id)
    lock_identity(db, f"list-item:{list_id}:{paper_id}")
    if db.get(ListItem, (project_id, list_id, paper_id)) is None:
        db.add(ListItem(project_id=project_id, list_id=list_id, publication_id=paper_id))
        db.commit()
    return {"added": True}


register_document_routes(api, session, owner, scoped_project, library_item, lock_identity)
register_evidence_routes(api, session, owner, scoped_project, lock_identity, evidence_source_events)
register_search_routes(api, session, owner, scoped_project, canonical_metadata, observation_events)
register_comparison_routes(api, session, owner, scoped_project, lock_identity, canonical_metadata, observation_events)
register_opportunity_routes(api, session, owner, scoped_project, lock_identity, canonical_metadata, observation_events)
register_workspace_routes(api, session, owner, scoped_project, lock_identity, canonical_metadata, observation_events, origin)
