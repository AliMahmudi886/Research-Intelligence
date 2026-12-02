# Phase 6 gate — Paper comparison and evidence graph

2 December 2026. **Implemented for scoped pairwise review and bounded relationship exploration.** Real publisher citation metadata was verified. The comparable-results gold set still requires rights-cleared PDFs and independent domain review.

## Delivered

- **Compare reviewed papers** builds a two-column matrix from the latest eligible extraction and accepted field revisions. Eight rows preserve exact values, attribution, missing or unresolved states, and PDF passage links. The server verifies anchor offsets and hashes again. Equal metric labels and units leave comparability unknown until the pair is reviewed. Different units produce a noncomparable precheck without conversion or ranking.
- A comparison review records a rationale, snapshot, revision, and where applicable, a stated restriction. Comparable and restricted decisions require exact shared quotes with anchors from both papers for task, population, dataset version, split, metric definition, direction and protocol. A changed extraction, lost anchor, or new source notice supersedes the older review. It remains in history.
- **Explore evidence relationships** projects typed edges from scoped PostgreSQL records. It shows citation paths and publication years, author and affiliation records, deposited topics, reviewed methods and datasets, reported results and metrics, and disagreements. The projection deduplicates edges. Metadata edges identify the provider observation and field. Scientific edges link reviewed passages. A citation requires an explicit deposited DOI reference with exactly one target in the graph scope.
- Candidate disagreement and reviewed contradiction have distinct states. A contradiction requires a current comparable review, two different reviewed source passages, a shared proposition, reasoning, and explicit reviewer confirmation of incompatibility. Numeric differences alone create no disagreement edge.
- Graph traversal follows outgoing citations from an optional selected paper. Limits are 30 scoped papers, 160 returned edges, and two citation hops. Author identity shares an explicitly deposited ORCID when available. Without one, names stay separate per paper. Affiliation names remain paper-scoped, and shared method or dataset labels represent exact names. [Crossref REST metadata documentation](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)

## Verification

| Check | Result |
|---|---|
| PostgreSQL migration | Isolated Phase 5 schema upgraded to revision 0005 and Alembic reported no pending changes. |
| Automated software checks | Twenty-three passed, including four Phase 6 checks. Covered comparable, restricted, noncomparable and unknown pairs, missing or foreign anchors, duplicate DOI resolution, stale review revisions, withdrawal, candidate versus confirmed contradiction, citation cycle and project scope. |
| Bounded synthetic graph | A fixture with 31 candidate papers loaded 30. From 240 metadata edges it returned 160 and reported 80 omitted. Five local calls measured 16 ms median and 16 ms maximum server time in one run. This measurement is specific to the fixture. |
| Browser at 390 px and Docker Compose | Compared two synthetic PDF results with incompatible units, saved a pair review, opened the methods/results graph, and followed a relationship to the highlighted original passage. No horizontal window overflow or page exceptions in this flow. |
| Live metadata | Imported SummEval and the referenced DOI 10.18653/v1/D19-1307 from live Crossref via the application. The graph showed a directed citation with its deposited DOI and observation provenance. [SummEval record](https://api.crossref.org/works/10.1162/tacl_a_00373) · [Referenced record](https://api.crossref.org/works/10.18653/v1/d19-1307) |

This phase compares a pair at a time and uses conservative literal alignment. It leaves comparisons relying on semantic equivalence, unit conversion, evidence synthesis across more than two papers, and broader graph traversal to later work. Missing edges can reflect unavailable deposits or sources outside the capped project view. The synthetic review validates the software workflow. Scientific comparability accuracy on real results remains open.
