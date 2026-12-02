# Phase 5 gate — Project search and extractive answers

2 December 2026. **Implemented for authorized, local project text.** The frozen software fixture passed. The rights-cleared, held-out scientific corpus benchmark remains open.

## Delivered

- **Search passages** searches the current project with optional reading-list and publication-year filters. **Ask from sources** supports up to four short questions and returns exact, source-linked excerpts for matching parts. Missing parts show insufficient evidence. The response names its search scope, checks its date, and counts metadata-only, partially parsed, unready, and withheld papers.
- The lexical baseline uses PostgreSQL English full-text search, a GIN expression index, all-term matching, and cover-density ranking. A case-insensitive exact-phrase filter supports identifiers and names in passage text. Titles and metadata provide citation context. They are outside full-text matching so a publication can only contribute if a passage matches. [PostgreSQL text search](https://www.postgresql.org/docs/16/textsearch-controls.html) · [GIN indexes](https://www.postgresql.org/docs/16/textsearch-indexes.html)
- Eligible inputs are the latest readable, permitted PDF run per included or pending library paper. Excluded screening entries, unreadable documents, missing rights, out-of-range or unknown years under a year filter, and known source notices are scoped out. A past notice remains relevant if a provider later omits it. The PDF reader also checks rights again when a link is opened.
- Returned excerpts are checked against the stored page offsets and SHA-256. A link reopens the specific document revision, parse run, page and passage. The answer path quotes text and preserves wording, including qualifications within the excerpt. It abstains on recognized causal explanation or ranking requests. Results are evidence candidates for inspection.
- Search, scope counts and anchor verification run within a database snapshot. Each part returns at most ten verified passages from forty candidates. A project-scoped trace records mode, filters, eligible run IDs, outcome, cited IDs and elapsed server time. It omits question text and excerpts. The search path is local and has no model or external lookup step.

## Verification

| Check | Result |
|---|---|
| PostgreSQL migration | Isolated Phase 4 schema upgraded to revision 0004. Alembic reported no pending changes. An eligible query plan used the GIN index with sequential scans disabled for the index-eligibility check. |
| Automated software checks | Nineteen passed, including four Phase 5 checks. Exercised project/list boundaries, year filters, old parses, source notices, revoked rights, partial parse counts, anchor corruption, inert document text, trace privacy and invalid query input. |
| Frozen synthetic retrieval fixture | Three generated papers, eight passages, nine requests and ten question parts. Six parts had one expected passage each, four had no eligible answer for the tested question. The six expected passages ranked first and the other four parts abstained. Recall@10 1.00, Precision@10 0.10 with a fixed denominator of ten, MRR 1.00 and nDCG@10 1.00 across the six relevant parts. |
| Timing on the synthetic fixture | One local run recorded a median 15 ms and maximum 27 ms of server-side retrieval time. This trace timing excludes connection latency, browser rendering and trace commit. The tiny corpus is unsuitable for a performance guarantee. |
| Browser at 390 px and Docker Compose | Uploaded an authorized synthetic PDF, observed one searchable and one metadata-only paper, retrieved a partial answer with a run trace, opened the highlighted source passage, and matched an exact identifier. The viewport had no horizontal overflow or page exceptions. |
| Real publication corpus | A fresh direct request for the FactCC publisher PDF timed out. Rights verification and held-out relevance judgments for real publications remain open. See [the Phase 4 gate](PHASE_4_GATE.md) and [the Phase 3 gate](PHASE_3_GATE.md). |

The baseline can miss paraphrases, evidence spread across lines, and corpus-specific terminology. Causal or comparative conclusions require evidence beyond lexical matching. Dense retrieval, reranking and generated synthesis remain outside this phase. Real corpus coverage, precision at scale and adjudicated answerability still need measurement.
