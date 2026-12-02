import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from research import main
from research.models import Project, utc_now
from research.sources import Crossref, SourceError, normalize_crossref, normalize_doi


DOI = "10.18653/v1/2020.emnlp-main.750"
ACL_ID = "2020.emnlp-main.750"


def raw(title="Crossref title", kind="proceedings-article", doi=DOI):
    return {"DOI": doi, "type": kind, "title": [title], "abstract": "Excluded from cache and storage"}


def provider(handler):
    return Crossref(client=httpx.Client(transport=httpx.MockTransport(handler)))


class ConnectorTests(unittest.TestCase):
    def test_normalization_and_missing_identifier(self):
        self.assertEqual(normalize_doi("HTTPS://DOI.ORG/10.18653/V1/2020.EMNLP-MAIN.750"), DOI)
        with self.assertRaises(SourceError):
            normalize_doi("missing DOI")
        self.assertNotIn("abstract", normalize_crossref(raw()).fields)

    def test_partial_pagination_and_cached_response(self):
        seen = []

        def handler(req):
            seen.append(req.url.params["cursor"])
            return httpx.Response(200, json={"message": {
                "items": [raw()] * 7 + [{"DOI": 123}],
                "next-cursor": "provider-page-2",
            }})

        crossref = provider(handler)
        records, cursor, _, partial = crossref.search("summary")
        self.assertEqual((len(records), cursor, partial), (7, "provider-page-2", True))
        self.assertEqual(len(crossref.search("summary")[0]), 7)
        crossref.next_request = 0
        crossref.search("summary", cursor)
        self.assertEqual(seen, ["*", "provider-page-2"])

    def test_rate_limit_and_timeout(self):
        crossref = provider(lambda _: httpx.Response(429, headers={"Retry-After": "9"}))
        with self.assertRaises(SourceError) as first:
            crossref.lookup(DOI)
        self.assertEqual((first.exception.code, first.exception.retry_after), ("throttled", 9))
        with self.assertRaises(SourceError) as repeated:
            crossref.lookup(DOI)
        self.assertEqual(repeated.exception.code, "throttled")

        def disconnect(req):
            raise httpx.ReadTimeout("test timeout", request=req)

        with self.assertRaises(SourceError) as timeout:
            provider(disconnect).lookup(DOI)
        self.assertEqual(timeout.exception.code, "timeout")


class MetadataIntegration(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.headers = {"Origin": main.origin}

    def sign_in(self):
        response = self.client.post("/v1/session", json={"secret": os.environ["RESEARCH_OWNER_SECRET"]}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertIn("SameSite=strict", response.headers["Set-Cookie"])

    def create_project(self):
        response = self.client.post("/v1/projects", json={
            "name": "Test " + uuid4().hex,
            "question": "Which metrics were used?",
            "criteria": "English ACL papers",
        }, headers=self.headers)
        self.assertEqual(response.status_code, 201, response.text)
        return "/v1/projects/" + response.json()["id"]

    def add_sample(self, project):
        return self.client.post(project + "/papers", json={
            "provider": "acl_manifest", "provider_id": ACL_ID,
        }, headers=self.headers)

    def test_session_origin_and_cross_project_boundaries(self):
        self.assertEqual(self.client.get("/v1/projects").status_code, 401)
        forbidden = self.client.post("/v1/session", json={"secret": "wrong"})
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(forbidden.headers["Cache-Control"], "no-store")
        self.assertEqual(forbidden.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.client.post("/v1/session", json={"secret": "wrong"}, headers=self.headers).status_code, 401)
        self.sign_in()
        first, second = self.create_project(), self.create_project()
        paper = self.add_sample(first).json()["id"]
        self.assertEqual(self.client.get(second + "/papers/" + paper).status_code, 404)
        with main.Session(main.engine) as db:
            foreign = Project(owner="synthetic-other-owner", name="Private", criteria="Private", question="Private")
            db.add(foreign)
            db.commit()
            foreign_id = foreign.id
        self.assertEqual(self.client.get("/v1/projects/" + foreign_id + "/papers").status_code, 404)
        self.assertEqual(self.client.delete("/v1/session", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/v1/projects").status_code, 401)

    def test_library_retry_linking_versions_and_lists(self):
        self.sign_in()
        project, other = self.create_project(), self.create_project()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.add_sample(project), range(2)))
        self.assertTrue(all(r.status_code == 200 for r in responses))
        sample = responses[0].json()
        paper = sample["id"]
        self.assertEqual(responses[1].json()["id"], paper)
        with patch.object(main.crossref, "lookup", return_value=(normalize_crossref(raw()), utc_now())):
            imported = self.client.post(project + "/papers", json={"provider": "crossref", "provider_id": DOI}, headers=self.headers)
        self.assertEqual(imported.status_code, 200, imported.text)
        merged = imported.json()
        self.assertEqual(merged["id"], paper)
        self.assertTrue({"crossref", "acl_manifest"}.issubset({r["provider"] for r in merged["sources"]}))
        self.assertEqual(merged["provenance"]["title"]["provider"], "crossref")
        self.assertEqual(merged["access_state"], "metadata_only")
        self.assertEqual([r["id"] for r in self.client.get(project + "/papers").json()], [paper])
        with patch.object(main.crossref, "lookup", return_value=(normalize_crossref(raw(kind="posted-content")), utc_now())):
            conflict = self.client.post(project + "/papers", json={"provider": "crossref", "provider_id": DOI}, headers=self.headers)
        self.assertEqual(conflict.status_code, 409)
        preprint_doi = "10.99999/synthetic-preprint"
        with patch.object(main.crossref, "lookup", return_value=(normalize_crossref(raw(kind="posted-content", doi=preprint_doi)), utc_now())):
            preprint = self.client.post(project + "/papers", json={"provider": "crossref", "provider_id": preprint_doi}, headers=self.headers)
        self.assertNotEqual(preprint.json()["id"], paper)
        reading_list = self.client.post(project + "/lists", json={"name": "Methods"}, headers=self.headers).json()["id"]
        path = "/lists/" + reading_list + "/papers/" + paper
        self.assertEqual(self.client.put(other + path, headers=self.headers).status_code, 404)
        self.assertEqual(self.client.put(project + path, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.put(project + path, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get(project + "/lists").json()[0]["papers"], [paper])
        updated = self.client.patch(project + "/papers/" + paper, json={"bookmarked": True, "screening": "included"}, headers=self.headers)
        self.assertTrue(updated.json()["bookmarked"])

    def test_refresh_status_and_cursor_scope(self):
        self.sign_in()
        project = self.create_project()
        paper = self.add_sample(project).json()["id"]

        def updates(req):
            if req.url.params.get("filter") == "updates:" + DOI:
                event = raw("Fixture correction", doi="10.99999/synthetic-correction")
                event["update-to"] = [{"DOI": DOI, "type": "correction"}]
                return httpx.Response(200, json={"message": {"items": [event]}})
            return httpx.Response(200, json={"message": raw()})

        with patch.object(main, "crossref", provider(updates)):
            path = project + "/papers/" + paper + "/refresh"
            first = self.client.post(path, headers=self.headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["refresh_status"], "ok")
        self.assertEqual(first.json()["source_update_events"][0]["event"]["update-to"][0]["type"], "correction")

        with patch.object(main.crossref, "lookup", return_value=(normalize_crossref(raw()), utc_now())), \
             patch.object(main.crossref, "updates", side_effect=SourceError("timeout")):
            partial = self.client.post(path, headers=self.headers)
        self.assertEqual(partial.json()["refresh_status"], "partial")
        self.assertTrue(partial.json()["source_update_events"])

        with patch.object(main.crossref, "search", return_value=([], "page-2", utc_now(), False)):
            token = self.client.get("/v1/discovery/search", params={"q": "factuality"}).json()["next_cursor"]
            follow = self.client.get("/v1/discovery/search", params={"q": "factuality", "cursor": token})
        self.assertEqual(follow.status_code, 200)
        mismatch = self.client.get("/v1/discovery/search", params={"q": "other topic", "cursor": token})
        self.assertEqual(mismatch.status_code, 422)
