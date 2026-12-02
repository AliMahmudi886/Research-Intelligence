# Research Intelligence — System architecture

Phase 1 design, 2 December 2026. A local-first modular application with a plain worker, one relational database and a private filesystem is the first deployment target. Use Next.js/TypeScript for a typed accessible UI and source pane, FastAPI/Pydantic for API contracts shared with Python document tooling, SQLAlchemy/Alembic for transaction and schema evolution, PostgreSQL for identity, jobs, relationships and full-text search. Keep framework version selection and lockfiles for Phase 2. Docker Compose for reproducible local and recovery profiles. Use a same-origin gateway so sessions and authorization have one browser entry point.

```mermaid
flowchart LR
  Researcher --> Web["Next.js workspace / reader"]
  Web --> API["FastAPI and policy checks"]
  API --> PG[("PostgreSQL: scopes, evidence, jobs, search")]
  API --> Disk[("Private document and export storage")]
  Worker["Bounded jobs and adapters"] <--> PG
  Worker <--> Disk
  Worker --> Sources["Approved scientific endpoints"]
  Worker --> Parser["Isolated parser without network"]
  Worker -. optional policy .-> Model["Local or approved model"]
```

```mermaid
flowchart TD
  Import["Source or upload"] --> Rights["Identity and rights decision"]
  Rights --> Metadata["Metadata library"]
  Rights --> Quarantine["Eligible bytes: quarantine and hash"]
  Quarantine --> Parse["Versioned parse and anchor generation"]
  Parse --> Index["Atomic index and readiness"]
  Index --> Scope["Authorized retrieval"]
  Scope --> Findings["Excerpts / extraction and review"]
  Findings --> Matrix["Comparison or draft revision"]
  Matrix --> Decision["Human approval of exact digest"]
  Decision --> Export["Rights and access recheck; export"]
```

## Canonical records and API

| Records | Identity and invariants |
|---|---|
| Workspace, user, membership, project, collection, collection item | Project boundary and per-project authorization; unique membership/items; researcher question and inclusion criteria versioned. |
| Publication family, publication version, identifier, provider source record, field observation | Conceptual family may relate a preprint and article; identifier values are namespaced; revisions and source snapshots are distinct. Store provider payload hash, fetch time, per-field original path/value and canonical-selection reason. Record time-stamped correction/retraction observations and dispute state. |
| Project paper, rights decision, document revision, blob | Project paper references publication version; rights record captures source, scope, allowed operations, license/authority and decision timestamp. Original digest identifies bytes inside the allowed trust boundary. Document revision binds publication version, origin, bytes and license evidence. |
| Parse run, page or structured element, passage, search projection | Run pins engine, options, artifact hashes and quality. Passage IDs bind immutable parse run, page/element, span and excerpt hash. Search projections can be replaced while older cited passages are retained subject to access and deletion. |
| Extraction run, field, claim, evidence link and decision | Immutable schemas and model versions. Claims distinguish author attribution, system inference and researcher writing. Evidence is scoped to an authorized passage or explicitly typed metadata. |
| Entity, evidence edge, comparison/cell, note, annotation, draft, revision, review, export | Typed edge includes evidence, derivation and reviewer state; approval attaches to an exact content hash. Notes can be edited without modifying paper evidence. Export records rights check and originating revision. |
| Job, attempt, audit, tombstone | Immutable attempt trail and current job lease/fence. Tombstones prevent resurrection on replay or restore. |

Versioned API groups under `/v1`: projects/collections and membership, discovery and source lookups, project papers and imports, jobs/status and cancellation, immutable document/page/passage reads, project search/questions, extraction/review, comparisons, graph and opportunities, notes/drafts/reviews/exports. FastAPI ships an OpenAPI contract; return stable scoped IDs, typed errors, opaque cursors and ETags where appropriate. Mutating import/job endpoints use idempotency keys, draft updates use revision preconditions, jobs return 202 plus status URL; browser polls initially. Authorization and scope enforcement details are in [Security and privacy](SECURITY_AND_PRIVACY.md).

## Ingestion, retrieval and operations

Commit metadata even when text is ineligible. Quarantine, validate, parse, extract (optional independent run), index and publish ready/partial, with separate rejected, failed, cancelled and superseded outcomes. Track status history and error codes by stage. Page-level parse quality drives partial results. A single PostgreSQL job table is a durable queue. Lease jobs with transaction row locking and fences, heartbeat, cap retries (initially two retries for transient errors), use dedupe keys per scope/document digest/stage/version/options, and commit state plus next-job outbox atomically. Stage blobs privately, finalize by digest and reconcile abandoned files. Late or cancelled workers cannot publish. Reprocessing creates a new run, promotes its index after validation, and keeps earlier citation targets resolvable while rights permit. See [Source strategy](DATA_SOURCE_STRATEGY.md) for publication changes.

Anchor PDFs with one-based page number plus normalized page boxes with rotation/crop mapping, page text offsets and section path. Anchor structured sources with stable element path/ID and offsets under a pinned parse. Distinguish exact canonical extracted excerpt and visual confidence, store nearby context, and expose text with an anchor warning if geometry is unavailable. Chunk by headings, paragraphs, caption/table boundaries and bounded length (initially 250–500 words and one paragraph overlap where compatible). Preserve row/column headers, units, footnotes and caption provenance. Suspect relationships require review before extracting values. Link passage hits to their original anchors and merge adjacent excerpts without changing anchors.

Start with PostgreSQL GIN `tsvector` and `ts_rank_cd` with title and section weights; English stemming plus an exact lookup path for identifiers and dataset names. Apply project, rights, date, collection, version and state filters before scoring, with cite-time rechecks. Preserve metadata-only records in a distinct discovery search scope. Benchmark BM25 against this sparse baseline when exact ranking quality warrants it. pgvector adds scoped dense candidates in the same DB after baseline; evaluate filtered candidate recall and RRF fusion. Qdrant adds separately synchronized vector infrastructure and an additional isolation surface; consider only after measured vector load or filtering trouble. OpenSearch adds BM25 and independent index scaling with extra sync/restore burden; consider after demonstrated search bottlenecks or lexical deficits. Introduce a cross-encoder, query expansion or multi-hop retrieval only through separate reviewed ablations. [PostgreSQL text search](https://www.postgresql.org/docs/current/textsearch-controls.html), [pgvector](https://github.com/pgvector/pgvector), [Qdrant](https://qdrant.tech/documentation/), [OpenSearch keyword search](https://docs.opensearch.org/latest/search-plugins/keyword-search/).

Store graph edges relationally with projected adjacency and bounded recursive paths, projected from reviewed claims and observed references. Consider Neo4j only if representative two-to-four-hop workloads fail latency or operational goals after indexed relational profiling. Keep Redis out until shared rate limits or cache contention justify it. Evaluate Celery for broker-backed worker scaling or Temporal for durable multi-service workflows with compensations if Postgres leases and persisted stages prove insufficient. Evaluate LangGraph only against measured checkpoint/review friction. Production may add private object storage, multi-instance failover, managed DB and per-tenant keys when availability and isolation require it. Start with structured logs and metrics for queue depth, retries, parser time, freshness, latency and budget. Add OpenTelemetry for cross-service trace gaps and Prometheus/Grafana when alerting and time-series retention justify them. Use migration checks, pinned build inputs, validated restores and recoverable deployment rollbacks; test production separately from the local demo.

## Parser feasibility and format staging

| Candidate | Expected strengths, operational cost and terms |
|---|---|
| Docling | PDF layout, table structure and provenance plus DOCX, HTML, Markdown and selected XML dialects. Model downloads and CPU/memory profiling required; use prepackaged artifacts offline. MIT code; audit backend and model terms individually. [Formats](https://docling-project.github.io/docling/usage/supported_formats/), [repository](https://github.com/docling-project/docling). |
| GROBID | Scholarly PDF to TEI, bibliographic metadata, sectioning, references and supported coordinates. Java/native service and model runtime. Add only where structural extraction data warrants it. Apache-2.0. [Repository](https://github.com/grobidOrg/grobid). |
| PyMuPDF | PDF geometry, rendering, text and optional OCR integration; upstream also describes newer layout/Office support. Lightweight native path expected for PDF. AGPL or commercial licensing makes adoption conditional on distribution review. [Repository](https://github.com/pymupdf/PyMuPDF). |
| Unstructured | Broad file partitioning, PDF strategy modes, DOCX/HTML/XML/Markdown/text; geometry and table fidelity vary by strategy. Native/ML extras increase packaging cost. Apache-2.0 library; audit optional components. [Repository](https://github.com/Unstructured-IO/unstructured). |
| Tesseract | CPU OCR on rasterized pages, text and coordinate outputs; layout/tables require surrounding logic. Install native engine and language data. Apache-2.0 code. [Repository](https://github.com/tesseract-ocr/tesseract). |
| PaddleOCR | OCR and structured document layout pipelines; evaluate complex layouts and higher model/runtime footprint on CPU or GPU. Apache-2.0 code; review selected weights. [Repository](https://github.com/PaddlePaddle/PaddleOCR). |

Phase 3 planning baseline: one Docling adapter for text-native PDF, supported per parser QA. See the [Phase 3 gate](PHASE_3_GATE.md) for the implemented PDFium decision and outstanding real-corpus evaluation. Measure two-column ordering, mathematical glyphs, tables/captions, anchors, CPU time and peak RAM on 12 representative PDFs plus failure fixtures. Consider Apache-2.0 [pypdf](https://github.com/py-pdf/pypdf) for generic text recovery with an explicit unverified-geometry warning if Docling produces no usable page text. Route mixed or scanned PDFs to partial/unsupported status initially. Phase 8 extension after MVP acceptance: introduce DOCX, HTML, UTF-8 Markdown/TXT and a defined JATS XML whitelist with typed structural anchors; arbitrary XML needs a schema mapping. Phase 9 OCR experiment applies Tesseract on pages flagged as image-only; require visual confirmation for low quality. Compare PaddleOCR on stratified scans if character error rate exceeds 5% or table relationship accuracy falls below 90% on the manually annotated sample. These are candidate performance triggers; no parser installations or fidelity tests ran in Phase 1.
