# Phase 9 gate — Verification and local recovery

2 December 2026. **The single-owner local profile passed the synthetic verification below. The independent scientific release gate remains open.** See the [methodology](AI_RESEARCH_METHODOLOGY.md#benchmark-and-release-gate) for the frozen reference study requirements and the [operating playbook](LOCAL_RECOVERY.md) for reproduction and recovery.

## Scientific behavior and software checks

Fresh PostgreSQL schema upgraded through revision 0007 with no pending Alembic changes. All 32 automated tests passed. The assessment uses authored fixture expectations. The scientific reference study requires independent human labels.

| Area | Observed software result | Evidence still needed for the scientific gate |
|---|---|---|
| Lexical retrieval | Three synthetic papers, eight passages, nine requests and ten subquestions. Six expected passages placed first and four absent parts abstained. Recall@10 1.00, Precision@10 0.10 with a fixed denominator of ten, MRR 1.00, nDCG@10 1.00. | Fifty held-out questions and pooled human-judged evidence anchors. |
| Extraction and citations | Five evidence workflow tests covered explicit review, units and table attribution, missing or corrupt passages, notices and reprocessing. Sixty out of sixty citation checks in the separate HTTP drill opened the expected text with the correct digest. All 30 absent answer parts abstained. | Field micro-F1 over 120 labeled fields and human support and completeness over up to 150 claims. |
| Comparability and graph | Four workflow tests covered protocols, unlike units, scope and reviewed contradiction. The graph fixture considered 31 papers, loaded 30, and reported 240 eligible edges with a 160-edge return cap. Five runs had 15 ms median and 20 ms maximum inside the test environment. | Forty independently labeled comparison decisions and per-class confusion. |
| Research opportunities | Four workflow tests covered insufficient evidence, screened scoped support, prior overlap and incomplete or stale evidence. | Two reviewers and 15 opportunity candidates assessed with the predefined rubric. |
| Access and approval | Scoped access and unauthorized requests were exercised against PostgreSQL. Cross-origin mutation denial includes no-store and nosniff. Upload rights, hash verification, immutable draft approval, superseded evidence, and withdrawn rights have regression coverage. | Independent security review and multi-user release checks after tenant and role boundaries are implemented. |

## End-to-end performance

The HTTP drill adds three generated text-native PDFs of 20 pages each to a fresh project through the built Next.js proxy, FastAPI, PostgreSQL and the isolated PDFium worker. Each generated page contains three simple lines. Sample ACL records serve as identifiers and the generated pages are independent fixtures. Search uses the PostgreSQL English lexical index. Requests are serial. Durations use host monotonic timing, 250 ms PDF status polling, and nearest-rank p95. Client latency includes the local proxy and round trip. The first request of each mode ran after ingestion, with the Compose services already warm.

| Operation | N | Observed |
|---|---:|---|
| Upload to searchable, one PDF at a time | 3 | 2.454 s first job, 2.406 s and 2.156 s subsequent jobs. No failures among the three eligible PDFs. |
| Lexical search | 30 | 16 ms first, 16 ms p50, 31 ms p95, 32 ms maximum. |
| Two-part extractive answer | 30 | 16 ms first, 31 ms p50, 47 ms p95 and maximum. |
| PDF parser container | 1 | Cgroup peak 52.3 MiB. Configured and verified at 768 MiB, 1.5 CPU and 64 processes. |

Measured on an Intel Core i5-12400 Windows host with Docker Desktop allocating 12 logical CPUs and about 7.6 GiB to Linux. Docker Compose 2.34.0, Python 3.12.11, PostgreSQL 16.14, Node 22.23.2, PDFium binding 5.15.2. The HTTP drill used local unaided algorithms with zero model calls. The dataset size, warm stack, simple page layout, and serial load constrain these numbers.

## Parser and service boundary

Live Docker inspection confirmed network mode `none`, no routes beyond loopback, read-only root filesystem, a dedicated spool and no private document volume in the parser container. The parser ran as UID 10001 with all Linux capabilities dropped and privilege escalation disabled. The API and database-side worker also drop capabilities and disable privilege escalation. Twelve fixture layouts checked exact text and painted regions. Malformed, encrypted and over-page-limit PDFs exercised rejection. The timeout regression injects subprocess timeout and verifies the 120-second caller limit and controlled failure. The timeout check exercises the timeout path in isolation.

## Backup, restore and erasure

Two independent Compose destinations were restored from separate snapshots of the same fixture workspace. Each snapshot covered three original PDFs, 60 render files and 180 indexed passages. The integrity inventory matched after restore. The HTTP check reopened a saved note, three rendered images and a historical passage, then reproduced the same approved Markdown bytes. The local backup command took 8.36 s and 7.16 s. The offline restore command took 12.59 s and 9.73 s. These times exclude starting and verifying the recovered web stack. A snapshot attempt while the workspace was live, restore into an occupied destination and restore from a corrupted dump were all refused. The corrupted dump failed before destination volumes were created.

For both deletion drills, the database, document and spool volumes disappeared. A clean restart under the same name listed no projects and returned 404 for four historical content routes. This verifies logical erasure of the named workspace. Encryption and expiry of real backups require owner-managed storage. Granular deletion, verified tombstone replay and production recovery objectives remain open. [Local recovery procedures](LOCAL_RECOVERY.md)

## Independent benchmark handoff

The synthetic fixtures and performance command are version-controlled. The real reference corpus remains to be acquired and adjudicated. The ACL Anthology is a candidate source for the computational linguistic slice. The anthology’s licensing report identifies a CC BY 4.0 policy for its newer material and flags the need to document third-party rights. The originating host’s direct request for one sample PDF timed out after 12 seconds. Record rights per item before redistribution. [ACL Anthology licensing report](https://www.aclweb.org/adminwiki/index.php/2020Q3_Reports%3A_Anthology_Director)

For the reference study, record paper identifier, version, URL, verified reuse basis, attribution, retrieval timestamp and content SHA-256. Freeze document and topic splits before tuning. For each question retain intent, answerability, gold spans or alternate accepted spans, necessary facts and the exclusion rationale for near misses. Two reviewers submit independent judgments for fields, support, comparability and opportunities, with a recorded resolution and published denominators. Keep synthetic or failure-mode cases in their own results table. Image-only pages still require OCR before retrieval. Parser and retrieval alternatives remain unmeasured on an independent corpus.
