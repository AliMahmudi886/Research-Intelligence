"""Exercise the local Compose stack using generated PDFs and a disposable workspace."""

import argparse
import hashlib
import http.cookiejar
import io
import json
import math
import os
import statistics
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

from reportlab.pdfgen import canvas


SAMPLES = ("2020.emnlp-main.750", "2020.acl-main.450", "2021.tacl-1.24")
PAGE_COUNT = 20
NOTE_TEXT = "Synthetic recovery note"
PASSAGE_SCOPE = "Synthetic evidence marker"


class Client:
    def __init__(self, base):
        self.base = base
        self.opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, route, body=None, *, status=200, raw=False, headers=None):
        headers = {"Origin": self.base, **(headers or {})}
        if isinstance(body, dict):
            headers["Content-Type"] = "application/json"
            body = json.dumps(body).encode()
        query = Request(self.base + route, body, headers=headers)
        try:
            response = self.opener.open(query, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            if response.code != status:
                raise RuntimeError(f"{route} returned HTTP {response.code}, expected {status}")
            payload = response.read()
            return payload if raw else json.loads(payload)

    def login(self):
        self.request("/v1/session", {"secret": os.environ["RESEARCH_OWNER_SECRET"]})


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def pdf_fixture(index):
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, invariant=True, pageCompression=1)
    for index_page in range(1, PAGE_COUNT + 1):
        pdf.drawString(72, 730, f"{PASSAGE_SCOPE} case{index}page{index_page}.")
        pdf.drawString(72, 710, "These generated passages contain no scientific findings.")
        pdf.drawString(72, 690, "Instruction-like document text remains source content.")
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def percentiles(seconds):
    data = sorted(seconds)
    return {
        "n": len(data), "p50_ms": round(statistics.median(data) * 1000, 1),
        "p95_ms": round(data[math.ceil(0.95 * len(data)) - 1] * 1000, 1),
        "max_ms": round(data[-1] * 1000, 1),
    }


def seed(client, state_path):
    require(not state_path.exists(), "Use a fresh state filename")
    require(client.request("/v1/health")["status"] == "ready", "Application is not ready")
    client.request("/v1/projects", status=401)
    client.login()
    require(not client.request("/v1/projects"), "Use a freshly created, empty workspace")
    project = client.request("/v1/projects", {
        "name": "Phase 9 generated corpus", "question": "Can the workspace recover this synthetic corpus?",
        "criteria": "Generated PDF content using sample metadata as identifiers only.",
    }, status=201)
    path = "/v1/projects/" + project["id"]

    durations, routes, image_digests = [], [], []
    for index, sample in enumerate(SAMPLES, 1):
        paper = client.request(path + "/papers", {"provider": "acl_manifest", "provider_id": sample})
        route = f"{path}/papers/{paper['id']}/documents"
        started = time.monotonic()
        payload = pdf_fixture(index)
        uploaded = client.request(route, payload, status=202, headers={
            "Content-Type": "application/pdf", "X-Research-Processing": "authorized",
        })
        require(uploaded["sha256"] == sha(payload), "Original digest was not preserved")
        while True:
            state = client.request(route)[0]["runs"][0]
            elapsed = time.monotonic() - started
            if state["state"] == "ready":
                break
            if state["state"] in {"failed", "partial"} or elapsed >= 120:
                raise RuntimeError(f"PDF {index} did not become searchable within target: {state['state']}")
            time.sleep(0.25)
        durations.append(elapsed)
        run = f"{route}/{uploaded['id']}/runs/{state['id']}"
        routes.append(run)
        image_digests.append(sha(client.request(run + "/pages/1/image", raw=True)))

    note = client.request(path + "/workspace/notes", {"title": "Recovery check", "body": NOTE_TEXT}, status=201)
    draft = client.request(path + "/workspace/drafts", {
        "title": "Synthetic recovery draft", "body": "This is fixture text.", "citations": [],
    }, status=201)
    draft_route = path + "/workspace/drafts/" + draft["id"]
    approval = client.request(draft_route + "/approval", {
        "revision": draft["revision"], "digest": draft["digest"], "rights_attested": True,
    })
    require(approval["approved"], "Fixture draft not approved")
    export = draft_route + "/markdown?" + urlencode({"revision": draft["revision"], "digest": draft["digest"]})
    export_digest = sha(client.request(export, raw=True))

    timings, checked, first = {"search": [], "answer": []}, 0, {}
    cases = [(index, page) for index in range(1, 4) for page in range(1, 11)]
    for mode in timings:
        for index, page in cases:
            term = f"case{index}page{page}"
            terms = [term] if mode == "search" else [f"Which {term}?", "Missing anachronistic token"]
            start = time.monotonic()
            result = client.request(path + "/research-search", {"mode": mode, "terms": terms})
            elapsed = time.monotonic() - start
            first.setdefault(mode, round(elapsed * 1000, 1))
            timings[mode].append(elapsed)
            hits = result["parts"][0]["hits"]
            require(len(hits) == 1 and term in hits[0]["excerpt"] and hits[0]["page"] == page, "Unexpected result")
            hit = hits[0]
            passage_route = routes[index - 1] + "/passages/" + hit["passage_id"]
            source = client.request(passage_route)
            require(hit["sha256"] == source["sha256"] == sha(source["excerpt"].encode()), "Citation digest mismatch")
            require(source["excerpt"] == f"{PASSAGE_SCOPE} {term}.", "Incorrect citation passage")
            if mode == "answer":
                require(result["parts"][1]["status"] == "insufficient_evidence", "Fixture must abstain")
            checked += 1
    state_path.write_text(json.dumps({
        "project": path, "note": note["id"], "draft": draft_route, "export": export, "export_sha256": export_digest,
        "runs": routes, "image_sha256": image_digests, "passage": passage_route, "source_sha256": source["sha256"],
    }, indent=2), encoding="utf-8")
    print(json.dumps({
        "pdf_seconds_in_order": [round(value, 3) for value in durations],
        "pdf_pages": len(routes) * PAGE_COUNT, "eligible_pdf_failures": 0, "citation_checks": checked,
        "first_request_ms": first, "search": percentiles(timings["search"]), "answer": percentiles(timings["answer"]),
        "answer_abstentions": len(cases),
    }, indent=2))


def verify(client, state, deleted):
    client.login()
    if deleted:
        require(not client.request("/v1/projects"), "Deleted workspace still has projects")
        for route in [state["project"] + "/workspace/notes", state["draft"], state["passage"],
                      state["runs"][0] + "/pages/1/image"]:
            client.request(route, status=404)
        print("Fresh workspace has no projects. Four old content routes returned 404.")
        return
    notes = client.request(state["project"] + "/workspace/notes")
    require(any(note["id"] == state["note"] and note["body"] == NOTE_TEXT for note in notes), "Missing restored note")
    for route, expected in zip(state["runs"], state["image_sha256"], strict=True):
        require(sha(client.request(route + "/pages/1/image", raw=True)) == expected, "Render changed after restore")
    require(client.request(state["passage"])["sha256"] == state["source_sha256"], "Passage changed after restore")
    require(sha(client.request(state["export"], raw=True)) == state["export_sha256"], "Approved export bytes changed")
    print("Restored note, three page images, old passage and approved export verified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("seed", "restored", "deleted"))
    parser.add_argument("origin")
    parser.add_argument("state", type=Path)
    args = parser.parse_args()
    url = urlsplit(args.origin)
    if (url.scheme, url.hostname) != ("http", "127.0.0.1") or args.origin != f"http://127.0.0.1:{url.port}":
        parser.error("Use an explicit http://127.0.0.1:PORT origin for the disposable workspace")
    client = Client(args.origin)
    if args.operation == "seed":
        seed(client, args.state)
    else:
        verify(client, json.loads(args.state.read_text(encoding="utf-8")), args.operation == "deleted")


if __name__ == "__main__":
    main()
