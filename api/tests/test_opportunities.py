import os
import unittest

from fastapi.testclient import TestClient

import test_comparison
from research import main
from research.document_models import Document, ParseRun


class OpportunityWorkflow(unittest.TestCase):
    new_project = test_comparison.ComparisonWorkflow.new_project
    remove_projects = test_comparison.ComparisonWorkflow.remove_projects
    paper = test_comparison.ComparisonWorkflow.paper
    add_run = test_comparison.ComparisonWorkflow.add_run
    reviewed_paper = test_comparison.ComparisonWorkflow.reviewed_paper
    comparison = test_comparison.ComparisonWorkflow.comparison
    review = test_comparison.ComparisonWorkflow.review

    def setUp(self):
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.origin = {"Origin": main.origin}
        signed = self.client.post("/v1/session", json={"secret": os.environ["RESEARCH_OWNER_SECRET"]}, headers=self.origin)
        self.assertEqual(signed.status_code, 200)
        self.project = self.new_project()
        self.base = f"/v1/projects/{self.project}/opportunities"

    def post(self, url, data):
        return self.client.post(url, headers=self.origin, json=data)

    def proposal(self, references, basis="reported_limitation"):
        return self.post(self.base, {
            "title": "Synthetic robustness study", "basis": basis,
            "question": "Does a second synthetic split change calibration?",
            "hypothesis": "The second split reduces the calibration error.",
            "experiment": "Evaluate identical predictions on both splits with a fixed evaluator.",
            "outcome_measure": "Paired absolute calibration error",
            "data_access": "Generated examples available locally.",
            "feasibility_costs": "One local CPU hour.",
            "limitations": "Synthetic inputs and a single evaluator.",
            "evidence": references,
        })

    def reviewed_limit(self):
        paper, anchors, route = self.reviewed_paper(number=91, failed=True)
        return {"paper_id": paper, "field": "limitation", "passage_id": anchors[2]}, route

    def review_data(self, row, outcome="scoped_support"):
        return {
            "snapshot": row["snapshot"], "expected_revision": row["latest_revision"], "outcome": outcome,
            "rationale": "Reviewed against the logged synthetic records only.",
            "reviewed_scope": "Bounded synthetic comparison of the listed records",
            "acknowledge_scope_limits": True,
            "rubric": {"relevance": 1, "feasibility": 1, "evidence": 1, "prior_art": 1},
        }

    def manual(self, url, database="Synthetic external index", *, overlap=False, empty=False):
        items = [] if empty else [{"title": "Generated comparison record", "url": "https://example.test/fixture",
                                  "relation": "overlap" if overlap else "different",
                                  "notes": "Synthetic source was screened against the stated question."}]
        return self.post(url + "/searches/manual", {
            "database": database, "executed_on": "2024-06-01", "query": "calibration split",
            "year_from": 2020, "year_to": 2024, "inclusion": "Only specified benchmark methods.",
            "coverage_limits": "Fixture archive only.", "retrieved": len(items), "screened": len(items),
            "related": len(items), "work": items,
        })

    def local(self, url, query):
        return self.post(url + "/searches/local", {
            "query": query, "matching": "exact", "inclusion": "Synthetic comparison passages only.",
            "coverage_limits": "Indexed project PDF text.", "year_from": 2020, "year_to": 2025,
        })

    def test_zero_results_retains_unverified_and_insufficient_review(self):
        ref, _ = self.reviewed_limit()
        first = self.proposal([ref])
        self.assertEqual(first.status_code, 201, first.text)
        draft = first.json()
        self.assertEqual(draft["novelty_state"], "unverified")
        self.assertEqual(draft["evidence"][0]["id"], ref["passage_id"])
        path = self.base + "/" + draft["id"]
        local = self.local(path, "missing artificial identifier")
        self.assertEqual(local.status_code, 201, local.text)
        self.assertEqual(local.json()["searches"][0]["search"]["retrieved"], 0)
        empty = self.manual(path, empty=True).json()
        denied = self.post(path + "/reviews", self.review_data(empty))
        self.assertEqual(denied.json()["detail"], "documented_prior_art_required")
        accepted = self.post(path + "/reviews", self.review_data(empty, "insufficient_evidence"))
        self.assertEqual(accepted.status_code, 201, accepted.text)
        self.assertEqual(accepted.json()["novelty_state"], "unverified")
        self.assertEqual(accepted.json()["current_review"]["outcome"], "insufficient_evidence")
        self.assertEqual(self.post(path + "/reviews", self.review_data(empty, "insufficient_evidence")).status_code, 409)

    def test_screened_scope_then_overlap_supersedes(self):
        ref, _ = self.reviewed_limit()
        row = self.proposal([ref]).json()
        _, parse_id, _ = self.paper(["Synthetic priorwork retrieval tag."], title="Synthetic indexed prior work")
        path = self.base + "/" + row["id"]
        local = self.local(path, "priorwork retrieval").json()["searches"][0]
        self.assertEqual(local["search"]["retrieved"], 1)
        candidate = local["candidates"][0]
        self.assertEqual(candidate["run_id"], parse_id)
        endpoint = path + "/searches/" + local["id"] + "/screen"
        invalid = self.post(endpoint, {"items": [{"passage_id": ref["passage_id"], "relation": "context", "notes": "Wrong source"}]})
        self.assertEqual(invalid.json()["detail"], "prior_art_candidate_unavailable")
        valid = self.post(endpoint, {"items": [{"passage_id": candidate["passage_id"], "relation": "context",
                                                "notes": "Distinct generated comparison"}]})
        self.assertEqual(valid.status_code, 201)
        self.assertEqual(self.post(endpoint, {"items": [{"passage_id": candidate["passage_id"], "relation": "context",
                                                        "notes": "Duplicate"}]}).status_code, 409)
        logged = self.manual(path).json()
        approved = self.post(path + "/reviews", self.review_data(logged))
        self.assertEqual(approved.status_code, 201, approved.text)
        self.assertEqual(approved.json()["novelty_state"], "scoped_support")

        with main.Session(main.engine) as db, db.begin():
            db.get(Document, candidate["document_id"]).rights_basis = "revoked_fixture"
        after_revoke = self.client.get(path).json()
        self.assertEqual(after_revoke["novelty_state"], "unverified")
        self.assertFalse(after_revoke["searches"][0]["usable"])
        self.assertEqual(after_revoke["searches"][0]["candidates"], [])
        self.assertTrue(after_revoke["history"][0]["superseded"])

        overlap = self.manual(path, "Second generated archive", overlap=True).json()
        self.assertEqual(self.post(path + "/reviews", self.review_data(overlap)).json()["detail"],
                         "overlap_blocks_scoped_support")
        recorded = self.post(path + "/reviews", self.review_data(overlap, "prior_art_overlap"))
        self.assertEqual(recorded.status_code, 201, recorded.text)
        self.assertEqual(recorded.json()["novelty_state"], "prior_art_overlap")

    def test_source_dispute_and_scope_integrity(self):
        first, a, _ = self.reviewed_paper(number=91, failed=True)
        second, b, _ = self.reviewed_paper(number=86, failed=False)
        refs = [{"paper_id": first, "field": "limitation", "passage_id": a[2]},
                {"paper_id": second, "field": "limitation", "passage_id": b[2]}]
        self.assertEqual(self.proposal(refs, "disagreement").status_code, 422)
        matrix = self.comparison(first, second).json()
        mapping = {first: a[2], second: b[2]}
        left, right = [mapping[paper["id"]] for paper in matrix["papers"]]
        candidate = self.review(matrix, status="unknown", disagreement={
            "state": "candidate", "proposition": "Calibration failed.", "left_passage": left,
            "right_passage": right, "reasoning": "Opposed synthetic observations.",
        })
        self.assertEqual(candidate.status_code, 201)
        created = self.proposal(refs, "disagreement")
        self.assertEqual(created.status_code, 201, created.text)
        row = created.json()
        path = self.base + "/" + row["id"]
        self.assertEqual(self.review(candidate.json(), status="unknown").status_code, 201)
        superseded = self.client.get(path).json()
        self.assertFalse(superseded["evidence_current"])
        self.assertFalse(superseded["evidence"])
        self.assertEqual(self.post(path + "/reviews", self.review_data(superseded)).json()["detail"],
                         "proposal_evidence_superseded")
        foreign = self.new_project("synthetic-other-owner")
        self.assertEqual(self.client.get(path.replace(self.project, foreign)).status_code, 404)
        self.assertEqual(self.proposal(refs, "method_dataset").status_code, 422)

    def test_review_rubric_and_manual_counts_not_trusted_by_default(self):
        ref, _ = self.reviewed_limit()
        draft = self.proposal([ref]).json()
        path = self.base + "/" + draft["id"]
        self.assertEqual(self.post(path + "/searches/manual", {
            "database": "Archive", "query": "keyword", "executed_on": "2024-01-01",
            "inclusion": "In scope", "coverage_limits": "Tiny sample", "retrieved": 0, "screened": 1, "related": 1,
        }).status_code, 422)
        self.assertEqual(self.post(path + "/reviews", self.review_data(draft, "prior_art_overlap")).json()["detail"],
                         "prior_art_overlap_evidence_required")
        failed = {**self.review_data(draft), "rubric": {"relevance": 0, "feasibility": 1, "evidence": 1, "prior_art": 1}}
        self.assertEqual(self.post(path + "/reviews", failed).json()["detail"], "review_scope_rubric_required")
