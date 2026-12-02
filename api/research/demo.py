"""Seed the explicitly isolated demo with fictional publications and bundled PDFs."""

import os
import time
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from .models import LibraryItem, Observation, Project, Publication
from .sources import Record


TITLE = "Mosaic retrieval study (synthetic demo)"
DRAFT_TITLE = "Mosaic demo literature review"
FIXTURES = Path(__file__).resolve().parents[1] / "demo_data"
PAPERS = (
    ("atlas", "Atlas: retrieval under controlled conditions", 2024),
    ("beacon", "Beacon: retrieval on a shifted corpus", 2025),
)


def identifier(name):
    return str(uuid5(NAMESPACE_URL, "research-intelligence/demo/v1/" + name))


def seed_library(engine):
    project_id = identifier("project")
    with Session(engine) as db, db.begin():
        projects = db.scalars(select(Project.id)).all()
        if projects and project_id not in projects:
            raise RuntimeError("Demo seeding requires a new workspace or the existing demo project.")
        if project_id in projects:
            return project_id
        db.add(Project(id=project_id, owner="local-owner", name=TITLE,
                       question="How do changes to the evaluation corpus affect comparison?",
                       criteria="Fictional documents created for the local software demonstration."))
        for key, title, year in PAPERS:
            paper_id = identifier(key)
            db.add(Publication(id=paper_id, identity=f"demo_fixture:{key}", kind="report"))
            db.flush()
            record = Record(provider="demo_fixture", provider_id=key, doi=None, kind="report", fields={
                "title": [title], "published": {"date-parts": [[year]]},
                "author": [{"family": "Demo fixtures", "given": "Research Intelligence"}],
                "container-title": ["Research Intelligence synthetic collection"],
            })
            db.add(Observation(publication_id=paper_id, provider=record.provider,
                               provider_id=record.provider_id, digest=record.digest(), fields=record.fields))
            db.add(LibraryItem(project_id=project_id, publication_id=paper_id, bookmarked=key == "atlas",
                               screening="included"))
    return project_id


def upload_fixture(client, project, name):
    route = f"{project}/papers/{identifier(name)}/documents"
    response = client.post(route, params={"name": name + ".pdf"}, content=(FIXTURES / f"{name}.pdf").read_bytes(),
                           headers={"Content-Type": "application/pdf", "X-Research-Processing": "authorized"})
    document = response.raise_for_status().json()
    return route, document["id"]


def wait_and_extract(client, route, identifier):
    deadline = time.monotonic() + 125
    while time.monotonic() < deadline:
        items = client.get(route).raise_for_status().json()
        document = next(item for item in items if item["id"] == identifier)
        ready = next((run for run in document["runs"] if run["state"] == "ready"), None)
        if ready:
            extraction = f"{route}/{identifier}/runs/{ready['id']}/evidence"
            evidence = client.get(extraction).raise_for_status().json()
            if evidence["current_input"] and not evidence["runs"]:
                client.post(extraction).raise_for_status()
            return
        if not any(run["state"] in {"queued", "processing"} for run in document["runs"]):
            error = document["runs"][0]["error"] or document["runs"][0]["state"]
            raise RuntimeError(f"Demo PDF processing failed ({error}).")
        time.sleep(0.5)
    raise RuntimeError("Demo PDF processing did not finish in time.")


def seed_workspace(client, project):
    notes = project + "/workspace/notes"
    if not client.get(notes).raise_for_status().json():
        client.post(notes, json={
            "title": "Demo walkthrough",
            "body": "Search for Mosaic synthetic evaluation corpus. Open a cited passage, then use the PDF reader "
                    "to inspect and review an evidence proposal. Compare Atlas and Beacon with their protocol "
                    "differences in mind. The publications and results are fictional.",
        }).raise_for_status()
    drafts = project + "/workspace/drafts"
    if not client.get(drafts).raise_for_status().json():
        client.post(drafts, json={
            "title": DRAFT_TITLE, "body": "Atlas [1] and Beacon [2] illustrate corpus and protocol differences. "
                                           "Both publications are fictional examples.",
            "citations": [{"paper_id": identifier(key)} for key, *_ in PAPERS],
        }).raise_for_status()


def main():
    if os.environ.get("RESEARCH_DEMO_SEED") != "1":
        raise SystemExit("Run the demo launcher in the isolated Compose project.")
    engine = create_engine(os.environ["DATABASE_URL"])
    origin = os.environ["RESEARCH_ORIGIN"]
    # Hold a single database lock across the otherwise independently committed API calls.
    with engine.begin() as lock:
        lock.execute(text("SELECT pg_advisory_xact_lock(hashtext('research-intelligence-demo-seed'))"))
        project = "/v1/projects/" + seed_library(engine)
        with httpx.Client(base_url="http://api:8000", headers={"Origin": origin}, timeout=15, trust_env=False) as client:
            client.post("/v1/session", json={"secret": os.environ["RESEARCH_OWNER_SECRET"]}).raise_for_status()
            jobs = [upload_fixture(client, project, key) for key, *_ in PAPERS]
            for route, document_id in jobs:
                wait_and_extract(client, route, document_id)
            seed_workspace(client, project)
    print(f'Demo ready. Select "{TITLE}" in the workspace.')


if __name__ == "__main__":
    main()
