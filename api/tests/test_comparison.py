import os
import statistics
import unittest
from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

import test_search
from research import main
from research.comparison import DIMENSIONS
from research.document_models import Document, ParseRun
from research.models import Observation, Publication, utc_now
from research.sources import normalize_crossref


QUOTES = {
    "task": "factuality assessment", "population": "English news summaries",
    "dataset_version": "Synthetic News v2", "split": "held-out test split",
    "metric_definition": "harmonic mean of precision and recall",
    "direction": "higher is better", "protocol": "fixed three-rater protocol",
}


class ComparisonWorkflow(unittest.TestCase):
    new_project = test_search.SearchWorkflow.new_project
    remove_projects = test_search.SearchWorkflow.remove_projects
    paper = test_search.SearchWorkflow.paper
    add_run = test_search.SearchWorkflow.add_run

    def setUp(self):
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.origin = {"Origin": main.origin}
        signed = self.client.post("/v1/session", json={"secret": os.environ["RESEARCH_OWNER_SECRET"]}, headers=self.origin)
        self.assertEqual(signed.status_code, 200)
        self.project = self.new_project()

    def reviewed_paper(self, *, number, unit="%", failed=True, year=2024):
        metric_quote = f"F1 reached {number}{unit if unit == '%' else ' ' + unit}."
        protocol_quote = "; ".join(QUOTES.values()) + "."
        finding = "Calibration failed on the held-out test split." if failed else "Calibration did not fail on the held-out test split."
        lines = ["Result: " + metric_quote, "Evaluation protocol: " + protocol_quote, "Limitation: " + finding,
                 "Dataset: Synthetic News v2.", "Method: Manual screening."]
        paper, run_id, anchors = self.paper(lines, year=year, title=f"Synthetic study {number}")
        with main.Session(main.engine) as db:
            document_id = db.get(ParseRun, run_id).document_id
        endpoint = f"/v1/projects/{self.project}/papers/{paper}/documents/{document_id}/runs/{run_id}/evidence"
        extraction = self.client.post(endpoint, headers=self.origin)
        self.assertEqual(extraction.status_code, 201)
        route = f"{endpoint}/{extraction.json()['id']}/reviews/"
        for field, index, value in (("metric_result", 0, metric_quote), ("protocol", 1, protocol_quote),
                                     ("limitation", 2, finding), ("dataset", 3, "Synthetic News v2."),
                                     ("method", 4, "Manual screening.")):
            decision = {"expected_revision": 0, "outcome": "accepted", "attribution": "author_reported",
                        "reason": "Synthetic manual inspection", "value": value, "passage_ids": [anchors[index]]}
            if field == "metric_result":
                decision["metric"] = {"label": "F1", "number": str(number), "unit": unit}
            result = self.client.post(route + field, json=decision, headers=self.origin)
            self.assertEqual(result.status_code, 201, result.text)
        return paper, anchors, route

    def comparison(self, first, second):
        return self.client.get(f"/v1/projects/{self.project}/comparison", params={"left_id": first, "right_id": second})

    def review(self, matrix, **changes):
        request = {"left_id": matrix["papers"][0]["id"], "right_id": matrix["papers"][1]["id"],
                   "snapshot": matrix["snapshot"], "expected_revision": matrix["latest_revision"],
                   "status": "comparable", "rationale": "Same documented methodology in the synthetic fixtures.", **changes}
        return self.client.post(f"/v1/projects/{self.project}/comparison/reviews", json=request, headers=self.origin)

    def graph(self, **filters):
        return self.client.get(f"/v1/projects/{self.project}/evidence-graph", params=filters)

    def metadata(self, paper_id, **data):
        with main.Session(main.engine) as db, db.begin():
            old = db.scalar(select(Observation).where(Observation.publication_id == paper_id)
                            .order_by(Observation.checked_at.desc(), Observation.id).limit(1))
            checked_at = max(utc_now(), old.checked_at + timedelta(microseconds=1))
            db.add(Observation(publication_id=paper_id, provider=old.provider, provider_id=old.provider_id,
                               digest=uuid4().hex, fields={**old.fields, **data}, checked_at=checked_at))

    def test_comparable_pair_revision_and_reviewed_contradiction(self):
        first, a, route = self.reviewed_paper(number=91, failed=True)
        second, b, _ = self.reviewed_paper(number=86, failed=False)
        matrix = self.comparison(second, first).json()
        self.assertEqual(matrix["status"], "unknown")
        refs = {first: a, second: b}
        left, right = [refs[paper["id"]] for paper in matrix["papers"]]
        self.assertEqual(self.review(matrix).json()["detail"], "comparison_dimensions_required")
        conditions = {name: {"quote": QUOTES[name], "left_passage": left[1], "right_passage": right[1]}
                      for name in DIMENSIONS}
        erroneous = {**conditions, "split": {**conditions["split"], "right_passage": left[1]}}
        self.assertEqual(self.review(matrix, conditions=erroneous).json()["detail"], "comparison_condition_unverified")
        dispute = {"state": "confirmed", "proposition": "Calibration failed on the held-out test split.",
                   "left_passage": left[2], "right_passage": right[2], "reasoning": "One asserts and one denies the same finding."}
        self.assertEqual(self.review(matrix, conditions=conditions, disagreement=dispute).json()["detail"],
                         "contradiction_requires_comparable_review")
        candidate = self.review(matrix, status="unknown", disagreement={**dispute, "state": "candidate"})
        self.assertEqual(candidate.status_code, 201, candidate.text)
        edges = self.graph(view="disputes").json()["edges"]
        self.assertEqual([edge["type"] for edge in edges], ["CANDIDATE_DISAGREEMENT"])
        restricted = self.review(candidate.json(), status="restricted", restriction="Use only the held-out test split.",
                                 conditions=conditions)
        self.assertEqual(restricted.status_code, 201, restricted.text)
        self.assertEqual(restricted.json()["status"], "restricted")
        confirmed = self.review(restricted.json(), conditions=conditions,
                                disagreement={**dispute, "confirms_incompatible_claims": True})
        self.assertEqual(confirmed.status_code, 201, confirmed.text)
        self.assertEqual(confirmed.json()["status"], "comparable")
        edge, = self.graph(view="disputes").json()["edges"]
        self.assertEqual((edge["type"], len(edge["provenance"])), ("CONTRADICTS", 2))
        self.assertEqual(edge["proposition"], dispute["proposition"])
        self.assertEqual(self.review(matrix, conditions=conditions).status_code, 409)
        amended = self.client.post(route + "metric_result", headers=self.origin, json={
            "expected_revision": 1, "outcome": "rejected", "reason": "Synthetic correction",
        })
        self.assertEqual(amended.status_code, 201)
        new = self.comparison(first, second).json()
        self.assertEqual(new["status"], "unknown")
        self.assertTrue(new["history"][0]["superseded"])
        self.assertEqual(self.graph(view="disputes").json()["edges"], [])

    def test_noncomparable_and_cross_project_boundaries(self):
        first, a, _ = self.reviewed_paper(number=91)
        second, b, _ = self.reviewed_paper(number=86, unit="points")
        matrix = self.comparison(first, second).json()
        self.assertEqual(matrix["status"], "noncomparable")
        self.assertEqual(matrix["reasons"], ["units_differ"])
        self.assertNotIn("rank", matrix)
        self.assertEqual(self.review(matrix).json()["detail"], "metric_pair_unverified")
        stored = self.review(matrix, status="noncomparable")
        self.assertEqual(stored.status_code, 201)
        foreign = self.new_project("synthetic-other-owner")
        foreign_paper, _, _ = self.paper(project=foreign)
        self.assertEqual(self.comparison(first, foreign_paper).status_code, 404)
        self.assertEqual(self.graph(root=foreign_paper).status_code, 404)
        self.assertEqual(self.graph(root=first, depth=3).status_code, 422)
        self.metadata(first, **{"update-to": [{"type": "retraction"}]})
        limited = self.comparison(first, second).json()
        self.assertTrue(limited["history"][0]["superseded"])
        self.assertTrue(any(paper["retracted"] for paper in limited["papers"]))

    def test_citation_paths_people_chronology_and_duplicate_doi(self):
        first, _, _ = self.paper(year=2021, title="First")
        second, _, _ = self.paper(year=2023, title="Second")
        third, _, _ = self.paper(year=2022, title="Third")
        with main.Session(main.engine) as db:
            dois = {key: db.get(Publication, key).doi for key in (first, second, third)}
        author = {"given": "Synthetic", "family": "Researcher", "ORCID": "https://orcid.org/0000-0001-2345-678X",
                  "affiliation": [{"name": "Synthetic Institute"}]}
        self.metadata(first, reference=[{"DOI": dois[second]}, {"DOI": dois[second].upper()}], subject=["Synthetic topic"], author=[author])
        self.metadata(second, reference=[{"DOI": dois[third]}], author=[author])
        self.metadata(third, reference=[{"DOI": dois[first]}])
        graph = self.graph(root=first, view="citations", depth=2).json()
        self.assertEqual(graph["citation_distances"], {first: 0, second: 1, third: 2})
        self.assertEqual(set((edge["source"], edge["target"]) for edge in graph["edges"]),
                         {(first, second), (second, third)})
        self.assertTrue(all(edge["provenance"][0]["observation_id"] for edge in graph["edges"]))
        self.assertEqual([row["id"] for row in graph["chronology"]], [first, third, second])
        people = self.graph(view="people").json()
        self.assertEqual(len([node for node in people["nodes"] if node["kind"] == "author"]), 1)
        self.assertEqual(len([node for node in people["nodes"] if node["kind"] == "institution"]), 2)
        self.assertEqual([edge["type"] for edge in self.graph(view="topics").json()["edges"]], ["STUDIES_TOPIC"])
        duplicate, _, _ = self.paper(title="Ambiguous edition")
        with main.Session(main.engine) as db, db.begin():
            db.get(Publication, duplicate).doi = dois[second]
        self.assertEqual(self.graph(root=first, view="citations").json()["edges"], [])

    def test_graph_bounds_and_metadata_reference_minimization(self):
        minimal = normalize_crossref({"DOI": "10.1000/source", "reference": [
            {"DOI": "10.1000/target", "unstructured": "Excluded full reference text"}, {"unstructured": "Excluded"},
        ], "subject": ["Synthetic topic"]})
        self.assertEqual(minimal.fields["reference"], [{"DOI": "10.1000/target"}])
        times = []
        for number in range(31):
            paper, _, _ = self.paper(title=f"Bound fixture {number}")
            self.metadata(paper, author=[{"given": "Researcher", "family": str(index)} for index in range(8)])
        for _ in range(5):
            graph = self.graph(view="people").json()
            self.assertTrue(graph["papers_truncated"])
            self.assertEqual((len(graph["chronology"]), len(graph["edges"]), graph["omitted_edges"]), (30, 160, 80))
            times.append(graph["duration_ms"])
        print(f"\nBound synthetic graph: 31 candidate papers, 30 loaded, 240 edges before cap, "
              f"median={statistics.median(times)} ms, max={max(times)} ms across {len(times)} local runs.")
