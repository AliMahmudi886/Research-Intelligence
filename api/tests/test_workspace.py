import os
import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from pybtex.database import parse_string
from sqlalchemy import select

import test_comparison
from research import main
from research.document_models import Document, ParseRun
from research.models import LibraryItem
from research.workspace_models import WorkspaceExport


class WorkspaceWorkflow(unittest.TestCase):
    new_project = test_comparison.ComparisonWorkflow.new_project
    remove_projects = test_comparison.ComparisonWorkflow.remove_projects
    paper = test_comparison.ComparisonWorkflow.paper
    add_run = test_comparison.ComparisonWorkflow.add_run
    reviewed_paper = test_comparison.ComparisonWorkflow.reviewed_paper
    metadata = test_comparison.ComparisonWorkflow.metadata

    def setUp(self):
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.origin = {"Origin": main.origin}
        signed = self.client.post("/v1/session", json={"secret": os.environ["RESEARCH_OWNER_SECRET"]}, headers=self.origin)
        self.assertEqual(signed.status_code, 200)
        self.project = self.new_project()
        self.base = f"/v1/projects/{self.project}/workspace"

    def post(self, url, data):
        return self.client.post(url, headers=self.origin, json=data)

    def draft(self, citations=()):
        response = self.post(self.base + "/drafts", {
            "title": "Synthetic review", "body": "Original discussion [1].\n<script>Example</script>",
            "citations": list(citations),
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def approval(self, path, item, attested=True):
        return self.post(path + "/approval", {
            "revision": item["revision"], "digest": item["digest"], "rights_attested": attested,
        })

    def export(self, path, item):
        return self.client.get(path + "/markdown", params={"revision": item["revision"], "digest": item["digest"]})

    def test_pdf_notes_keep_source_and_respect_project_and_document_access(self):
        paper, run_id, anchors = self.paper(["Source passage for a research note."])
        with main.Session(main.engine) as db:
            document_id = db.get(ParseRun, run_id).document_id
        passage_route = (f"/v1/projects/{self.project}/papers/{paper}/documents/{document_id}"
                         f"/runs/{run_id}/passages/{anchors[0]}")
        route = self.base + "/pdf-notes"
        self.assertEqual(self.client.get(route).json()["notes"], [])
        for index in range(21):
            saved = self.post(passage_route + "/annotations", {"body": f"Research note {index}"})
            self.assertEqual(saved.status_code, 201)
            if index == 0:
                first_note_id = saved.json()["id"]
        first = self.client.get(route).json()
        self.assertEqual(len(first["notes"]), 20)
        self.assertIsNone(first["previous_offset"])
        second = self.client.get(route, params={"offset": first["next_offset"]}).json()
        self.assertEqual(len(second["notes"]), 1)
        self.assertEqual(second["previous_offset"], 0)
        self.assertNotIn(second["notes"][0]["id"], {note["id"] for note in first["notes"]})
        filtered = self.client.get(route, params={"q": "Research note 0"}).json()
        self.assertEqual([note["id"] for note in filtered["notes"]], [first_note_id])
        item = first["notes"][0]
        self.assertEqual((item["paper_id"], item["run_id"], item["document_id"], item["passage_id"], item["page_number"]),
                         (paper, run_id, document_id, anchors[0], 1))
        self.assertEqual(item["excerpt"], self.client.get(passage_route).json()["excerpt"])
        other = self.new_project()
        self.assertEqual(self.client.get(route.replace(self.project, other)).json()["notes"], [])
        with TestClient(main.app) as signed_out:
            self.assertEqual(signed_out.get(route).status_code, 401)
        with main.Session(main.engine) as db, db.begin():
            db.get(Document, document_id).rights_basis = "revoked_fixture"
        self.assertEqual(self.client.get(route).json()["notes"], [])

    def test_pdf_note_search_combines_text_and_source_filters(self):
        def annotate(title, excerpt, body):
            paper, run_id, anchors = self.paper([excerpt], title=title)
            with main.Session(main.engine) as db:
                document_id = db.get(ParseRun, run_id).document_id
            endpoint = (f"/v1/projects/{self.project}/papers/{paper}/documents/{document_id}"
                        f"/runs/{run_id}/passages/{anchors[0]}/annotations")
            self.assertEqual(self.post(endpoint, {"body": body}).status_code, 201)
            return paper

        first = annotate("First source", "Variance was measured.", "Discuss the 25% threshold.")
        second = annotate("Second source", "Variance was estimated.", "Discuss the 250 threshold.")
        route = self.base + "/pdf-notes"

        def papers(**params):
            response = self.client.get(route, params=params)
            self.assertEqual(response.status_code, 200, response.text)
            return {row["paper_id"] for row in response.json()["notes"]}

        self.assertEqual(papers(q="  VARIANCE  "), {first, second})
        self.assertEqual(papers(q="variance", paper_id=second), {second})
        self.assertEqual(papers(q="25%"), {first})
        self.assertEqual(papers(q="25%", paper_id=second), set())
        self.assertEqual(self.client.get(route, params={"q": "x" * 221}).status_code, 422)
        exported = self.client.get(route + "/markdown", params={"q": "variance", "paper_id": first})
        self.assertEqual(exported.status_code, 200)
        self.assertIn("pdf-notes.md", exported.headers["content-disposition"])
        self.assertIn("no-store", exported.headers["cache-control"])
        self.assertIn("Discuss the 25% threshold", exported.text)
        self.assertNotIn("250 threshold", exported.text)
        self.assertNotIn("Variance was measured", exported.text)
        self.assertIn(f"{main.origin}/?project={self.project}&paper={first}", exported.text)
        with TestClient(main.app) as signed_out:
            self.assertEqual(signed_out.get(route + "/markdown").status_code, 401)

    def test_edit_pdf_note_preserves_source_and_detects_conflicting_edit(self):
        paper, run_id, anchors = self.paper(["Source passage", "Second passage"])
        with main.Session(main.engine) as db:
            document_id = db.get(ParseRun, run_id).document_id
        passage = (f"/v1/projects/{self.project}/papers/{paper}/documents/{document_id}"
                   f"/runs/{run_id}/passages/{anchors[0]}")
        original = self.post(passage + "/annotations", {"body": "Original note"}).json()
        route = f"{passage}/annotations/{original['id']}"
        payload = {"expected_body": original["body"], "body": "Updated note"}
        self.assertEqual(self.client.put(route, headers=self.origin, json=payload).status_code, 200)
        self.assertEqual(self.client.put(route, headers=self.origin, json=payload).status_code, 200)
        self.assertEqual(self.client.put(route, headers=self.origin,
                                         json={**payload, "body": "Stale edit"}).status_code, 409)
        self.assertEqual(self.client.put(route.replace(anchors[0], anchors[1]), headers=self.origin,
                                         json=payload).status_code, 404)
        item = self.client.get(self.base + "/pdf-notes").json()["notes"][0]
        self.assertEqual((item["id"], item["body"], item["passage_id"]),
                         (original["id"], "Updated note", anchors[0]))
        self.assertEqual(self.client.get(passage).json()["annotations"][0]["body"], "Updated note")

    def test_exact_approval_markdown_and_revision_conflict(self):
        paper, anchors, _ = self.reviewed_paper(number=91, failed=True)
        reference = {"paper_id": paper, "passage_id": anchors[2]}
        row = self.draft([reference])
        path = self.base + "/drafts/" + row["id"]
        self.assertEqual(self.export(path, row).json()["detail"], "draft_approval_required")
        self.assertEqual(self.approval(path, row, False).status_code, 422)
        tampered = {**row, "digest": "1" * 64}
        self.assertEqual(self.approval(path, tampered).status_code, 409)
        self.assertTrue(self.approval(path, row).json()["approved"])
        file = self.export(path, row)
        self.assertEqual(file.status_code, 200, file.text)
        self.assertIn("literature-review-r1.md", file.headers["content-disposition"])
        self.assertEqual(file.headers["cache-control"], "no-store")
        self.assertIn("Original discussion", file.text)
        self.assertNotIn("<script>", file.text)
        self.assertIn("Local passage", file.text)
        self.assertIn(anchors[2], file.text)
        self.assertNotIn("Calibration failed on the held-out test split.", file.text)
        payload = {"title": "Changed draft", "body": "New content", "citations": [reference], "expected_revision": 1}
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _: self.post(path + "/revisions", payload), range(2)))
        self.assertEqual(sorted(row.status_code for row in outcomes), [201, 409])
        latest = next(outcome.json() for outcome in outcomes if outcome.status_code == 201)
        self.assertFalse(latest["approved"])
        self.assertEqual(self.export(path, row).status_code, 409)
        self.assertEqual(self.export(path, latest).json()["detail"], "draft_approval_required")
        self.assertTrue(latest["history"][-1]["was_approved"])
        historical = self.client.get(path + "/revisions/1")
        self.assertEqual(historical.json(), {"revision": 1, "content": row["content"]})
        self.assertEqual(self.client.get(path + "/revisions/999").status_code, 404)
        other = self.new_project()
        self.assertEqual(self.client.get(path.replace(self.project, other) + "/revisions/1").status_code, 404)

    def test_changes_to_rights_and_source_invalidate_exports(self):
        paper, anchors, _ = self.reviewed_paper(number=91, failed=True)
        cited = self.draft([{"paper_id": paper, "passage_id": anchors[2]}])
        metadata_only = self.draft([{"paper_id": paper}])
        first = self.base + "/drafts/" + cited["id"]
        second = self.base + "/drafts/" + metadata_only["id"]
        self.assertEqual(self.approval(first, cited).status_code, 200)
        self.assertEqual(self.approval(second, metadata_only).status_code, 200)
        with main.Session(main.engine) as db, db.begin():
            db.get(Document, cited["sources"][0]["document_id"]).rights_basis = "revoked_fixture"
        self.assertEqual(self.export(first, cited).json()["detail"], "draft_sources_changed")
        self.assertEqual(self.export(second, metadata_only).status_code, 200)
        self.metadata(paper, **{"update-to": [{"type": "correction"}]})
        self.assertEqual(self.export(second, metadata_only).json()["detail"], "draft_sources_changed")
        self.assertFalse(self.client.get(second).json()["approved"])
        self.metadata(paper, **{"update-to": [{"type": "retraction"}]})
        attempt = self.post(second + "/revisions", {"title": "Renewed", "body": "Own words.",
                                                     "citations": [{"paper_id": paper}], "expected_revision": 1})
        self.assertEqual(attempt.status_code, 422)

    def test_bibtex_metadata_and_audit_in_real_parser(self):
        paper, _, _ = self.paper(title="Synthetic paper & experiments {2024}_#", year=2024)
        self.metadata(paper, author=[{"given": "Jane", "family": "Doe"}, {"given": "Jan", "family": "Šimek"}],
                      **{"container-title": ["Journal of Test & Evidence"]})
        excluded, _, _ = self.paper(title="Excluded work", screening="excluded")
        response = self.client.get(self.base + "/bibliography")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Excluded work", response.text)
        self.assertIn("project-library.bib", response.headers["content-disposition"])
        parsed = parse_string(response.text, "bibtex")
        self.assertEqual(len(parsed.entries), 1)
        entry = next(iter(parsed.entries.values()))
        self.assertEqual(entry.type, "article")
        self.assertEqual(entry.fields["year"], "2024")
        self.assertEqual(len(entry.persons["author"]), 2)
        self.assertIn("Šimek", str(entry.persons["author"][1]))
        self.assertIn("10.1000/", entry.fields["doi"])
        self.assertEqual(self.client.get(self.base + "/bibliography", params={"paper_id": excluded}).status_code, 404)
        with main.Session(main.engine) as db, db.begin():
            db.get(LibraryItem, (self.project, paper)).rights_basis = "revoked_fixture"
            events = db.scalars(select(WorkspaceExport).where(WorkspaceExport.project_id == self.project)).all()
            self.assertEqual([(row.format, len(row.digest)) for row in events], [("bibtex", 64)])
        self.assertEqual(self.client.get(self.base + "/bibliography", params={"paper_id": paper}).status_code, 404)

    def test_notes_and_drafts_remain_project_scoped(self):
        row = self.post(self.base + "/notes", {"title": "Note", "body": "Version one"}).json()
        path = f"{self.base}/notes/{row['id']}"
        changed = self.client.put(path, headers=self.origin, json={
            "title": "Note", "body": "Version two", "expected_version": 1,
        })
        self.assertEqual(changed.json()["version"], 2)
        self.assertEqual(self.client.put(path, headers=self.origin, json={
            "title": "Note", "body": "Conflicting version", "expected_version": 1,
        }).status_code, 409)
        draft = self.draft()
        other = self.new_project()
        foreign, _, _ = self.paper(project=other)
        self.assertEqual(self.client.get((self.base + "/drafts/" + draft["id"]).replace(self.project, other)).status_code, 404)
        response = self.post(self.base + "/drafts", {"title": "Invalid", "body": "Invalid citation",
                                                      "citations": [{"paper_id": foreign}]})
        self.assertEqual(response.status_code, 422)
