import hashlib
import io
import os
import subprocess
import tempfile

import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageChops
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen import canvas

from research import main
from research.document_models import ParseRun
from research.document_worker import claim, finish, locked_run
from research.models import Project, utc_now
from research.pdf_contract import ParsedResult
from research.parser_daemon import process
from research.pdf_parser import parse, Rejected


def pdf_fixture(pages=(((72, 730, "Research evidence first"),),), rotation=0, size=(612, 792), encrypt=None):
    out = io.BytesIO()
    pdf = canvas.Canvas(out, pagesize=size, encrypt=encrypt)
    for page in pages:
        pdf.setPageRotation(rotation)
        for x, y, text in page:
            pdf.drawString(x, y, text)
        pdf.showPage()
    pdf.save()
    return out.getvalue()


def dark_pixels(image):
    return ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, "white")).getbbox()


class ParserTests(unittest.TestCase):
    def render(self, contents):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / "source.pdf").write_bytes(contents)
        parse(root / "source.pdf", root)
        return ParsedResult.model_validate_json((root / "result.json").read_bytes()), root

    def test_twelve_geometry_and_text_layouts(self):
        layouts = [
            ("top left", (612, 792), 0, [(72, 730, "Evidence line left")]),
            ("top right", (612, 792), 0, [(360, 730, "Evidence line right")]),
            ("footer", (612, 792), 0, [(72, 65, "Evidence line footer")]),
            ("landscape", (792, 612), 0, [(120, 415, "Evidence line landscape")]),
            ("rotated 90", (612, 792), 90, [(72, 390, "Evidence line rotated90")]),
            ("rotated 180", (612, 792), 180, [(72, 730, "Evidence line rotated180")]),
            ("rotated 270", (612, 792), 270, [(72, 390, "Evidence line rotated270")]),
            ("separate columns", (612, 792), 0, [(65, 710, "Left evidence"), (341, 710, "Right evidence")]),
            ("caption", (612, 792), 0, [(70, 590, "Figure 1. Example caption"), (70, 540, "Caption context")]),
            ("numbers", (612, 792), 0, [(60, 620, "Metric F1 = 0.92"), (380, 620, "N = 100")]),
            ("small paper", (330, 470), 0, [(45, 315, "Small page anchor")]),
            ("legal paper", (612, 1008), 0, [(85, 900, "Tall page anchor")]),
        ]
        for label, dimensions, rotation, lines in layouts:
            with self.subTest(layout=label):
                result, root = self.render(pdf_fixture((lines,), rotation, dimensions))
                page = result.pages[0]
                self.assertEqual(page.quality, "text")
                excerpts = [page.text[s.start:s.end] for s in page.spans]
                self.assertCountEqual(excerpts, [line[2] for line in lines])
                with Image.open(root / "1.png") as image:
                    self.assertEqual(image.size, (page.width, page.height))
                    for span in page.spans:
                        self.assertEqual(len(span.boxes), 1)
                        x0, y0, x1, y1 = span.boxes[0]
                        pixels = (round(x0 * page.width), round(y0 * page.height),
                                  round(x1 * page.width), round(y1 * page.height))
                        self.assertTrue(dark_pixels(image.crop(pixels)))

    def test_parser_timeout_emits_bounded_error(self):
        with tempfile.TemporaryDirectory() as temporary, patch(
            "research.parser_daemon.subprocess.run", side_effect=subprocess.TimeoutExpired("parser", 120),
        ) as child:
            directory = Path(temporary)
            process(directory)
            self.assertEqual(child.call_args.kwargs["timeout"], 120)
            self.assertEqual((directory / "error").read_bytes(), b"parser_timeout")
            self.assertFalse((directory / "result.json").exists())

    def test_mixed_pages_and_file_rejections(self):
        result, _ = self.render(pdf_fixture(([(72, 730, "First page")], [])))
        self.assertEqual([page.quality for page in result.pages], ["text", "no_text_layer"])
        self.assertFalse(result.pages[1].spans)
        with self.assertRaisesRegex(Rejected, "invalid_pdf"):
            self.render(b"%PDF-1.7\nthis is not a readable PDF")
        with self.assertRaisesRegex(Rejected, "encrypted_pdf"):
            self.render(pdf_fixture(([(72, 730, "Encrypted text")],), encrypt=StandardEncryption("required")))
        with self.assertRaisesRegex(Rejected, "page_limit"):
            self.render(pdf_fixture(tuple([] for _ in range(151))))


class DocumentIntegration(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        env = patch.dict(os.environ, {"RESEARCH_DATA": str(self.root / "private")})
        env.start()
        self.addCleanup(env.stop)
        self.headers = {"Origin": main.origin}
        signed = self.client.post("/v1/session", json={"secret": os.environ["RESEARCH_OWNER_SECRET"]}, headers=self.headers)
        self.assertEqual(signed.status_code, 200)
        self.endpoint = self.project_endpoint()

    def project_endpoint(self):
        project = self.client.post("/v1/projects", json={
            "name": "Document fixture " + uuid4().hex, "question": "Synthetic question", "criteria": "Synthetic only",
        }, headers=self.headers).json()["id"]
        def cleanup_project():
            with main.Session(main.engine) as db, db.begin():
                db.delete(db.get(Project, project))
        self.addCleanup(cleanup_project)
        paper = self.client.post(f"/v1/projects/{project}/papers", json={
            "provider": "acl_manifest", "provider_id": "2020.emnlp-main.750",
        }, headers=self.headers).json()["id"]
        return f"/v1/projects/{project}/papers/{paper}/documents"

    def upload(self, contents, allowed=True):
        return self.client.post(self.endpoint, params={"name": "../../../fixture.pdf"}, content=contents,
                                headers={**self.headers, "Content-Type": "application/pdf",
                                         "X-Research-Processing": "authorized" if allowed else ""})

    def run_claimed(self, task, contents):
        run, token, *_ = task
        work = self.root / token
        work.mkdir()
        (work / "source.pdf").write_bytes(contents)
        process(work)
        self.assertTrue((work / "result.json").is_file())
        finish(main.engine, run, token, work)

    def test_attestation_stream_validation_and_scope(self):
        contents = pdf_fixture(([(65, 710, "Synthetic scope evidence")],))
        self.assertEqual(self.upload(contents, False).status_code, 422)
        self.assertEqual(self.upload(b"fake").status_code, 415)
        interrupted = self.client.post(self.endpoint, content=contents, headers={
            **self.headers, "Content-Type": "application/pdf", "X-Research-Processing": "authorized",
            "Content-Length": str(len(contents) + 1),
        })
        self.assertEqual(interrupted.status_code, 400)
        self.assertEqual(self.upload(b"X" * (25 * 1024 * 1024 + 1)).status_code, 413)
        self.assertEqual(list((self.root / "private" / "originals").glob("*")), [])
        response = self.upload(contents)
        self.assertEqual(response.status_code, 202, response.text)
        original = response.json()
        self.assertEqual(original["filename"], "fixture.pdf")
        self.assertEqual(original["rights_basis"], "user_attested_processing")
        self.assertEqual(original["sha256"], hashlib.sha256(contents).hexdigest())
        self.assertEqual(self.upload(contents).json()["id"], original["id"])
        project, paper = self.endpoint.split("/papers/")
        status_route = project + "/paper-pdf-status"
        self.assertEqual(self.client.get(status_route).json(), {paper.split("/")[0]: "queued"})
        other = self.project_endpoint()
        self.assertEqual(self.client.get(other.split("/papers/")[0] + "/paper-pdf-status").json(), {})
        with TestClient(main.app) as signed_out:
            self.assertEqual(signed_out.get(status_route).status_code, 401)
        wrong = f"{other}/{original['id']}/runs/{original['runs'][0]['id']}/pages"
        self.assertEqual(self.client.get(wrong).status_code, 404)
        self.assertEqual(len(list((self.root / "private" / "originals").glob("*.pdf"))), 1)

    def test_lease_recovery_and_stable_passage_after_reprocessing(self):
        payload = pdf_fixture(([(72, 730, "Lease and immutable citation evidence")], []))
        response = self.upload(payload).json()
        original_id = response["runs"][0]["id"]
        first = claim(main.engine)
        self.assertEqual(first[0], original_id)
        with main.Session(main.engine) as db, db.begin():
            db.get(ParseRun, original_id).lease_until = utc_now() - timedelta(seconds=1)
        recovered = claim(main.engine)
        self.assertEqual(recovered[3], first[1])
        self.assertNotEqual(first[1], recovered[1])
        with main.Session(main.engine) as db:
            self.assertIsNone(locked_run(db, original_id, first[1]))
        self.run_claimed(recovered, payload)
        route = f"{self.endpoint}/{response['id']}/runs"
        old = f"{route}/{original_id}"
        status = self.client.get(self.endpoint).json()[0]["runs"][0]
        self.assertEqual((status["state"], status["attempt"]), ("partial", 2))
        project, paper = self.endpoint.split("/papers/")
        status_route = project + "/paper-pdf-status"
        self.assertEqual(self.client.get(status_route).json(), {paper.split("/")[0]: "partial"})
        page = self.client.get(old + "/pages/1").json()
        snippet = page["passages"][0]
        self.assertEqual(page["text"][snippet["start"]:snippet["end"]], snippet["excerpt"])
        self.assertEqual(hashlib.sha256(snippet["excerpt"].encode()).hexdigest(), snippet["sha256"])
        target = old + "/passages/" + snippet["id"]
        image = self.client.get(old + "/pages/1/image")
        self.assertEqual(image.headers["Content-Type"], "image/png")
        self.assertIn("no-store", image.headers["Cache-Control"])
        foreign = self.project_endpoint()
        self.assertEqual(self.client.get(foreign + old[len(self.endpoint):] + "/pages/1/image").status_code, 404)
        annotation = self.client.post(target + "/annotations", json={"body": "Researcher's finding"}, headers=self.headers)
        self.assertEqual(annotation.status_code, 201)
        run = self.client.post(route, headers=self.headers).json()
        self.assertNotEqual(run["id"], original_id)
        self.assertEqual(self.client.get(status_route).json(), {paper.split("/")[0]: "queued"})
        self.assertEqual(self.client.post(route, headers=self.headers).json()["id"], run["id"])
        second = claim(main.engine)
        self.assertEqual(second[0], run["id"])
        self.run_claimed(second, payload)
        new_page = self.client.get(f"{route}/{run['id']}/pages/1").json()
        self.assertNotEqual(new_page["passages"][0]["id"], snippet["id"])
        old_passage = self.client.get(target).json()
        self.assertEqual(old_passage["excerpt"], snippet["excerpt"])
        self.assertEqual(old_passage["annotations"][0]["body"], "Researcher's finding")

    def test_find_passages_across_pdf_pages_with_run_scope(self):
        payload = pdf_fixture(([(72, 730, "Shared evidence and 25% threshold")],
                               [(72, 730, "Shared evidence and 250 threshold")]))
        response = self.upload(payload).json()
        suffix = f"/{response['id']}/runs/{response['runs'][0]['id']}/passage-search"
        route = self.endpoint + suffix
        self.assertEqual(self.client.get(route, params={"q": "shared"}).status_code, 404)
        self.run_claimed(claim(main.engine), payload)

        matches = self.client.get(route, params={"q": " SHARED   evidence "}).json()
        self.assertFalse(matches["truncated"])
        self.assertEqual([hit["page_number"] for hit in matches["matches"]], [1, 2])
        target = self.endpoint + suffix.removesuffix("/passage-search") + "/passages/" + matches["matches"][1]["id"]
        self.assertTrue(self.client.get(target).json()["boxes"])
        literal = self.client.get(route, params={"q": "25%"}).json()
        self.assertEqual([hit["page_number"] for hit in literal["matches"]], [1])
        self.assertEqual(self.client.get(route, params={"q": " "}).status_code, 422)
        self.assertEqual(self.client.get(self.project_endpoint() + suffix, params={"q": "shared"}).status_code, 404)
        with TestClient(main.app) as signed_out:
            self.assertEqual(signed_out.get(route, params={"q": "shared"}).status_code, 401)
