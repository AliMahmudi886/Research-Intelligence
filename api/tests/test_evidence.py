import hashlib
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from research import main
from research.document_models import Document, Page, ParseRun, Passage
from research.models import LibraryItem, Observation, Project, Publication


GOLD = {
    "objective": ("Objective: Compare three examples.", "needs_review"),
    "method": ("Method: We used a manual protocol.", "needs_review"),
    "dataset": ("Dataset: Synthetic Dataset A.", "needs_review"),
    "sample_size": ("Sample size: 60 examples.", "needs_review"),
    "protocol": ("Evaluation protocol: Held-out split.", "needs_review"),
    "baseline": ("Baseline: Majority choice.", "needs_review"),
    "metric_result": ("Result: F1 reached 91%.", "needs_review"),
    "limitation": ("Limitation: Only one language.", "needs_review"),
}


class EvidenceWorkflow(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.origin = {"Origin": main.origin}
        signed = self.client.post("/v1/session", json={"secret": os.environ["RESEARCH_OWNER_SECRET"]}, headers=self.origin)
        self.assertEqual(signed.status_code, 200)

    def source(self, lines, quality="text", owner="local-owner"):
        with main.Session(main.engine) as db, db.begin():
            project = Project(owner=owner, name="Synthetic review", question="Synthetic question", criteria="Synthetic only")
            publication = Publication(identity="synthetic:" + uuid4().hex, kind="proceedings-article")
            db.add_all([project, publication])
            db.flush()
            ids = project.id, publication.id
            db.add(LibraryItem(project_id=ids[0], publication_id=ids[1]))
            db.flush()
            document = Document(project_id=ids[0], publication_id=ids[1], digest="1" * 64, filename="synthetic.pdf",
                                byte_count=100, approval_actor=owner)
            db.add(document)
            db.flush()
            run = ParseRun(document_id=document.id, parser="fixture-v1", state="ready" if quality == "text" else "partial")
            db.add(run)
            db.flush()
            db.add(Page(run_id=run.id, number=1, width=600, height=800, text="\n".join(lines), quality=quality))
            db.flush()
            anchors = []
            offset = 0
            for line in lines:
                passage = Passage(run_id=run.id, page_number=1, start=offset, end=offset + len(line),
                                  excerpt=line, digest=hashlib.sha256(line.encode()).hexdigest(), boxes=[])
                db.add(passage)
                db.flush()
                anchors.append(passage.id)
                offset += len(line) + 1
            url = f"/v1/projects/{ids[0]}/papers/{ids[1]}/documents/{document.id}/runs/{run.id}/evidence"
        self.addCleanup(self.clean_source, *ids)
        return url, anchors, ids[1]

    def clean_source(self, project_id, paper_id):
        with main.Session(main.engine) as db, db.begin():
            db.delete(db.get(Project, project_id))
        with main.Session(main.engine) as db, db.begin():
            db.query(Observation).filter(Observation.publication_id == paper_id).delete()
            db.delete(db.get(Publication, paper_id))

    def extract(self, url):
        response = self.client.post(url, headers=self.origin)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def review(self, url, extraction_id, field, **values):
        physical = f"{url}/{extraction_id}/reviews/{field}"
        body = {"expected_revision": 0, "reason": "Synthetic manual inspection", "outcome": "accepted",
                "attribution": "author_reported", **values}
        return self.client.post(physical, json=body, headers=self.origin)

    def test_extract_needs_explicit_review_and_persists_corrections(self):
        url, anchors, _ = self.source([record[0] for record in GOLD.values()])
        first = self.extract(url)
        self.assertEqual(self.extract(url)["id"], first["id"])
        self.assertEqual(first["summary"], {})
        self.assertEqual(first["scope"]["passage_count"], 8)
        self.assertTrue(first["scope"]["complete"])
        for index, (field, (line, state)) in enumerate(GOLD.items()):
            item = first["proposals"][field]
            with self.subTest(field=field):
                self.assertEqual(item["state"], state)
                self.assertEqual(item["candidates"][0]["value"], line.split(": ", 1)[1])
                self.assertEqual(item["candidates"][0]["evidence"]["sha256"], hashlib.sha256(line.encode()).hexdigest())
                self.assertEqual(item["candidates"][0]["evidence"]["id"], anchors[index])

        target = first["id"]
        args = {"value": "F1 reached 91%.", "passage_ids": [anchors[6]]}
        no_unit = self.review(url, target, "metric_result", **args)
        self.assertEqual(no_unit.json()["detail"], "explicit_metric_required")
        mismatch = self.review(url, target, "metric_result", **args,
                               metric={"label": "F1", "number": "91", "unit": "points"})
        self.assertEqual(mismatch.json()["detail"], "metric_not_bound")
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: self.review(
                url, target, "metric_result", **args, metric={"label": "F1", "number": "91", "unit": "%"},
            ), range(2)))
        self.assertEqual(sorted(row.status_code for row in responses), [201, 409])
        accepted = next(row for row in responses if row.status_code == 201)
        self.assertEqual(accepted.json()["summary"]["metric_result"]["metric"]["unit"], "%")
        decline = self.review(url, target, "metric_result", outcome="rejected", attribution=None, expected_revision=1)
        self.assertEqual(decline.status_code, 201, decline.text)
        self.assertEqual(decline.json()["summary"], {})
        stored = self.client.get(url).json()["runs"][0]
        self.assertEqual([row["outcome"] for row in stored["history"]["metric_result"]], ["rejected", "accepted"])

    def test_table_attribution_and_invalid_outputs(self):
        lines = [
            "Result: Table 1 | F1 = 91% | F1 = 82%.",
            "Method: According to Alpha et al., we used a manual method.",
            "Limitation: We found no evidence that one split is always better.",
        ]
        url, anchors, _ = self.source(lines)
        result = self.extract(url)
        self.assertEqual([result["proposals"][field]["state"] for field in ("metric_result", "method")],
                         ["ambiguous", "ambiguous"])
        self.assertEqual(result["proposals"]["dataset"]["state"], "unassessed")
        other, foreign, _ = self.source(["Objective: Private fixture."], owner="synthetic-other-owner")
        self.assertEqual(self.client.get(other).status_code, 404)
        extract_id = result["id"]
        wrong_scope = self.review(url, extract_id, "method", value="manual method", passage_ids=foreign)
        self.assertEqual(wrong_scope.json()["detail"], "invalid_evidence_anchor")
        unsupported = self.review(url, extract_id, "method", value="randomized trial", passage_ids=[anchors[1]])
        self.assertEqual(unsupported.json()["detail"], "unsupported_value")
        value = "we used a manual method."
        mistaken_attribution = self.review(url, extract_id, "method", value=value, passage_ids=[anchors[1]])
        self.assertEqual(mistaken_attribution.json()["detail"], "cited_work_attribution_required")
        omitted_negation = self.review(url, extract_id, "limitation", value="one split is always better.",
                                       passage_ids=[anchors[2]])
        self.assertEqual(omitted_negation.json()["detail"], "qualifier_omitted")
        citation = {"attribution": "cited_work", "value": value, "passage_ids": [anchors[1]]}
        wrong_author = self.review(url, extract_id, "method", **citation, attributed_to="Beta et al.")
        self.assertEqual(wrong_author.json()["detail"], "unsupported_attribution")
        right_author = self.review(url, extract_id, "method", **citation, attributed_to="Alpha et al.")
        self.assertEqual(right_author.json()["summary"]["method"]["attributed_to"], "Alpha et al.")
        table = self.review(url, extract_id, "metric_result", value="F1 = 91%", passage_ids=[anchors[0]],
                            metric={"label": "F1", "number": "91", "unit": "%"})
        self.assertEqual(table.json()["detail"], "metric_context_ambiguous")
        obsolete = self.review(url, extract_id, "method", value=value, passage_ids=[anchors[1]], invented=True)
        self.assertEqual(obsolete.status_code, 422)

    def test_incomplete_or_corrupt_passages_never_become_not_reported(self):
        url, anchors, _ = self.source(["Objective: Synthetic question.", "Dataset: Corpus A."], quality="text_limited")
        with main.Session(main.engine) as db, db.begin():
            db.get(Passage, anchors[0]).digest = "2" * 64
        result = self.extract(url)
        self.assertEqual(result["scope"]["invalid_anchors"], 1)
        self.assertEqual(result["proposals"]["objective"]["state"], "unavailable")
        absent = self.review(url, result["id"], "limitation", outcome="not_reported", attribution=None)
        self.assertEqual(absent.json()["detail"], "inspected_scope_incomplete")
        damaged = self.review(url, result["id"], "objective", value="Synthetic question.", passage_ids=[anchors[0]])
        self.assertEqual(damaged.json()["detail"], "invalid_evidence_anchor")
        unresolved = self.review(url, result["id"], "limitation", outcome="unavailable", attribution=None)
        self.assertEqual(unresolved.json()["history"]["limitation"][0]["outcome"], "unavailable")
        self.assertEqual(unresolved.json()["summary"], {})

        capped, _, _ = self.source(["Objective: Question A.", "Method: Method B."])
        with patch("research.evidence_api.MAX_INPUT", 1):
            limited = self.extract(capped)
        self.assertTrue(limited["scope"]["truncated"])
        self.assertEqual(limited["proposals"]["method"]["state"], "unavailable")

    def test_source_notice_persists_and_withholds_summary(self):
        url, anchors, paper = self.source(["Objective: Synthetic objective."])
        first = self.extract(url)
        selected = {"value": "Synthetic objective.", "passage_ids": anchors}
        self.assertEqual(self.review(url, first["id"], "objective", **selected).status_code, 201)
        self.notice(paper, "correction")
        stale = self.client.get(url).json()["runs"][0]
        self.assertIn("source_status_changed", stale["stale_reasons"])
        self.assertEqual(stale["summary"], {})
        self.assertEqual(stale["history"]["objective"][0]["outcome"], "accepted")
        second = self.extract(url)
        self.assertNotEqual(first["id"], second["id"])
        missing = self.review(url, second["id"], "objective", **selected)
        self.assertEqual(missing.json()["detail"], "source_update_ack_required")
        acknowledged = self.review(url, second["id"], "objective", **selected, acknowledge_source_update=True)
        self.assertEqual(acknowledged.status_code, 201)
        self.notice(paper, "retraction")
        third = self.extract(url)
        self.assertTrue(third["retracted"])
        blocked = self.review(url, third["id"], "objective", **selected, acknowledge_source_update=True)
        self.assertEqual(blocked.json()["detail"], "source_retracted")
        self.notice(paper, None)
        self.assertTrue(self.client.get(url).json()["retracted"])

    def test_new_parse_preserves_history_and_blocks_old_review(self):
        url, anchors, _ = self.source(["Objective: Synthetic objective."])
        run_id = url.split("/")[-2]
        result = self.extract(url)
        args = {"value": "Synthetic objective.", "passage_ids": anchors}
        self.assertEqual(self.review(url, result["id"], "objective", **args).status_code, 201)
        with main.Session(main.engine) as db, db.begin():
            document_id = db.get(ParseRun, run_id).document_id
            previous = db.get(Document, document_id)
            newer = Document(project_id=previous.project_id, publication_id=previous.publication_id,
                             digest="3" * 64, filename="failed-fixture.pdf", byte_count=100,
                             approval_actor="local-owner")
            db.add(newer)
            db.flush()
            db.add(ParseRun(document_id=newer.id, parser="fixture-v1", state="failed"))
        self.assertIn("objective", self.client.get(url).json()["runs"][0]["summary"])
        with main.Session(main.engine) as db, db.begin():
            db.add(ParseRun(document_id=document_id, parser="fixture-v2", state="ready"))
        old = self.client.get(url).json()["runs"][0]
        self.assertIn("document_or_parse_superseded", old["stale_reasons"])
        self.assertEqual(old["summary"], {})
        self.assertEqual(old["history"]["objective"][0]["evidence"][0]["id"], anchors[0])
        self.assertEqual(self.review(url, result["id"], "objective", **args, expected_revision=1).status_code, 409)
        self.assertEqual(self.client.post(url, headers=self.origin).status_code, 409)

    def notice(self, publication, kind):
        with main.Session(main.engine) as db, db.begin():
            db.add(Observation(publication_id=publication, provider="crossref_updates", provider_id=publication,
                               digest=uuid4().hex, fields={"updates": [{"update-to": [{"type": kind}]}] if kind else []}))
