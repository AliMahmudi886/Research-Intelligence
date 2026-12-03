# Research Intelligence

Research Intelligence is a local workspace for discovering scientific papers, organizing a corpus and tracing publication records to their sources. The local workspace includes search, reviewed evidence, comparison, research opportunities, versioned literature reviews and approved exports. The Phase 10 release packages a reproducible local demo with sample PDFs, a walkthrough and an offline snapshot workflow.

**Download** the [demo ZIP from GitHub Releases](https://github.com/AliMahmudi886/Research-Intelligence/releases/download/v0.10.1-demo/research-intelligence-demo-v0.10.1-demo.zip), then follow the [demo quick start](DEMO.md).

## Run locally

Requires Docker Compose. From the repository root in PowerShell, generate a unique local owner secret and save it in an ignored file:

```powershell
if (-not (Test-Path .env)) {
  $localSecret = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
  Set-Content -LiteralPath .env -Value "RESEARCH_OWNER_SECRET=$localSecret"
}
docker compose up --build -d
```

Compose uses digest-pinned PostgreSQL, Python and Node base images by default. The release was verified using the defaults. Developers can configure an alternate Python base with `RESEARCH_PYTHON_IMAGE`.

Open [the workspace](http://127.0.0.1:8766/) and enter the value after the equals sign in `.env`. Keep that file private. The web service binds to loopback and proxies same-origin requests. PostgreSQL and FastAPI stay inside the Compose network. Set `RESEARCH_PORT` in `.env` if the default port is unavailable. Use this profile on a trusted local machine.

Create a project with an inclusion question and criteria. **Load ACL samples** provides three public metadata candidates without a live provider request. **Save and open PDF reader** takes you straight to the upload form for a new paper. The saved library shows the latest PDF status and can be filtered by title or DOI. **Search Crossref** makes an anonymous public API request using the entered title, terms or DOI. Paper details show metadata-only access, source observations and update notices. A notice check can complete partially when Crossref returns the DOI metadata but cannot return the update list.

Open **PDF reader** on a saved paper, select an authorized text-native PDF and confirm permission to process and store it. The PDF limit is 25 MiB and 150 pages. The original remains in private storage and the browser reads rendered page images and extracted passages. An image-only page can be viewed but has no selectable text. Select a passage to see its region, annotate it, or copy its permanent link. Reprocessing adds a new run, and the previous links continue to open the original run.

Under **Scientific evidence** in the PDF reader, generate proposals for the current parse. Select a field, inspect its source, and save a decision with attribution and rationale. The reviewed summary reflects current accepted decisions. Older decisions remain available in the review history. Label-based extraction runs locally.

Use **Find evidence in your PDFs** for text in the current project. **Search by keyword** accepts keywords or an exact phrase. **Ask a question** accepts one short question per line and shows how many questions have matching source passages. The reading-list and year filters set the search scope. Run traces retain scope and passage IDs.

Use **Compare reviewed papers** to inspect two papers and save a comparability decision with source passages. **Explore evidence relationships** shows citation paths, chronology and relationships with provenance. For papers saved in earlier versions, **Check Crossref** refreshes deposited citation metadata where Crossref has it.

Use **Research opportunities** to attach reviewed passages to an experiment proposal. Record a local project search and screen the returned candidates, or log an external search you performed. A review can record evidence coverage and scope, and empty results leave novelty unverified.

In **Literature review**, write a draft and attach permitted publication metadata or reviewed PDF passages. Review the saved version, confirm export rights and approve that revision to enable Markdown. Edits and changed sources require a new saved revision and approval. **Download library BibTeX** exports permitted bibliographic metadata directly.

The [API guide](API.md) includes examples and links to the local OpenAPI schema. Checks and known limits are in the [Phase 10 gate](PHASE_10_GATE.md), [Phase 9 gate](PHASE_9_GATE.md), [Phase 8 gate](PHASE_8_GATE.md), [Phase 7 gate](PHASE_7_GATE.md), [Phase 6 gate](PHASE_6_GATE.md), [Phase 5 gate](PHASE_5_GATE.md), [Phase 4 gate](PHASE_4_GATE.md), [Phase 3 gate](PHASE_3_GATE.md) and [Phase 2 gate](PHASE_2_GATE.md). The design and remaining stages are in [the roadmap](IMPLEMENTATION_ROADMAP.md).

## Development verification

Use Python 3.12 and Node.js 22. Install `api/requirements.txt`, `api/requirements-parser.txt`, and `api/requirements-test.txt` in a virtual environment and run `npm ci` in `web`. Point `DATABASE_URL` at a dedicated PostgreSQL 16 database using the `postgresql+psycopg` driver. Set a disposable `RESEARCH_OWNER_SECRET` of at least 32 characters and keep the default local origin, or configure `RESEARCH_ORIGIN` for the chosen port.

From `api`, using the environment's Python:

```powershell
python -m alembic upgrade head
python -m alembic check
python -m unittest discover -s tests -v
python -m uvicorn research.main:app --host 127.0.0.1 --port 8767 --no-access-log
```

The tests insert synthetic data. Use a disposable database. From `web`, run `npm run build` and `npm run start -- --hostname 127.0.0.1 --port 8766`. The app uses the loopback API at port 8767 by default. Prefer Compose for document testing so that the parser is isolated from the network and private database. The native API/web commands alone do not start a PDF worker. Keep the database and document volumes together when restarting Compose. Use the [local recovery playbook](LOCAL_RECOVERY.md) for snapshot, restore, logical erasure and the synthetic drill. Benchmark scope and measured results are in the [Phase 9 gate](PHASE_9_GATE.md).
