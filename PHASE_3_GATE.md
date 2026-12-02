# Phase 3 gate — Authorized PDF reading and passage anchors

2 December 2026. **Implemented for authorized text-native PDFs.** PDF evaluation on a rights-cleared publication corpus remains open. This build ships code and generated test data only.

## Delivered

- Project-scoped PDF upload after the researcher attests permission to store and process it. The API validates the declared type and PDF header, limits uploads to 25 MiB, fingerprints bytes with SHA-256, and makes same-paper reuploads idempotent.
- Private original and render storage, a durable PostgreSQL parse queue with leased attempts and fencing, a network-disabled parser with a read-only root filesystem, and a typed result boundary. The parser sees a quarantined copy and writes derived artifacts to a separate spool. The browser receives a PNG page and escaped text.
- A paper-level reader with document revisions, processing states, page navigation, selectable passage lines, highlight regions, annotations and permanent links. Each link resolves to a document revision and parse run. The server verifies project, publication, run and passage scope.
- Page-level partial states for missing text, uncertain geometry or truncation. Encrypted/corrupt PDFs and detected embedded attachments or document JavaScript are rejected from parsing. A failed input stays in private original storage. OCR is deferred.

## Parser decision

The Phase 1 recommendation identified Docling as the initial full layout option. Phase 3 uses pinned PyPDFium2/PDFium for embedded text, glyph geometry and page rendering. This reduces the deployable unit to CPU parsing without downloading a layout model during a job. Line anchors carry normalized top-left bitmap coordinates, one-based page number and offsets into canonical parser text. The same renderer projects PDF coordinates through the actual render transform. Complex reading order, glyph substitution, hidden text, caption associations, equations and table topology still require visual checking. This parser does not infer a comprehensive section tree or structured table relationships. Docling remains a candidate for an isolated, measured upgrade with separately reviewed model artifacts. [PyPDFium2 API](https://pypdfium2.readthedocs.io/en/stable/python_api.html) · [Docling configuration](https://docling-project.github.io/docling/reference/pipeline_options/)

## Reproducibility and rights

The fixtures in [test_documents.py](api/tests/test_documents.py) generate original synthetic data. Twelve layout cases cover varied geometry, rotation, separated columns, captions, numbers and page sizes. Additional synthetic cases cover mixed text/no-text, corrupt, encrypted and over-limit inputs. These fixtures support testing software behavior and region geometry. They carry no scientific conclusions.

The three ACL metadata candidates already have publisher URLs and identifiers. Direct retrieval from the Windows host timed out for FactCC, QAGS and SummEval, so the exact PDF bytes, checksum, per-item redistribution details and any third-party components were not verified in this phase. The demo has no bundled publication PDF. Free-to-read and per-item permission remain distinct. [FactCC](https://aclanthology.org/2020.emnlp-main.750/) · [QAGS](https://aclanthology.org/2020.acl-main.450/) · [SummEval](https://aclanthology.org/2021.tacl-1.24/) · [ACL copyright policy](https://aclanthology.org/faq/copyright/)

## Verification

| Check | Result |
|---|---|
| PostgreSQL migration | Upgraded an isolated Phase 2 schema to Phase 3; Alembic reported no pending schema changes. |
| Ten automated tests | Passed. Covered twelve fixture layouts with nonempty raster pixels inside coordinates, partial states, rejection, upload limits, rights attestation, duplicate intake, project isolation, lease expiry/reclaim and immutable old passage/annotation after reprocessing. Includes six Phase 2 tests. |
| Synthetic parser timing | Native Windows run processed a generated 20-page two-column document into 1,200 spans in 1.626 seconds with about 6.50 MB of PNG output. This single parser-only run excludes upload, queue wait and database writes. Peak CPU/RAM on publication PDFs remains unmeasured. |
| Upload boundary through Compose | A 26,214,400-byte synthetic PDF reached the API intact and produced a partial result. Adding one byte returned HTTP 413. The Next.js proxy limit is explicitly set above the API limit to avoid truncation. |
| Browser at 390 px | Authorized upload, scan warning, visible passage highlight, annotation, reprocessing, corrupt-file failure and reopening the original passage link all passed. No horizontal overflow or page exceptions in this flow. |
| Restart persistence | Restarted the Compose worker and offline parser. The earlier run's passage and annotation remained accessible. Expired-lease fencing is covered separately by an automated DB test. |
| Isolated Compose | Built and started on loopback with the Microsoft devcontainer Python base override. Inspected parser network mode as `none`, read-only root as enabled, memory hard cap as 768 MiB and user as non-root. The default Docker Hub Python image was not verified on this host. |

Real-publication reading order, isolated resource profiling on difficult inputs and per-file redistribution review are open. Phase 4's scientific extraction depends on qualified text and passage evidence from that corpus.
