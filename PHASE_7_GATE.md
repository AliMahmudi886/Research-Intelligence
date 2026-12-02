# Phase 7 gate — Research opportunities and prior-art review

2 December 2026. **Implemented as a bounded, reviewer-led workflow.** The application links a proposed experiment to current evidence, records search coverage and supports an explicitly scoped review. An independent scientific review and the real-publication opportunity benchmark remain open.

## Delivered

- **Research opportunities** captures an investigator-authored question, hypothesis, validation experiment, outcome measure, data/access requirements, feasibility and costs, and limitations. The basis distinguishes a reported limitation, a reviewed disagreement, a condition to investigate, cross-domain transfer, or a method/dataset pairing. The platform checks the source types and anchors, while the reviewer judges the substantive scientific connection.
- Proposals link current author-reported passages from reviewed fields. A reported limitation needs a limitation anchor. A method/dataset pairing needs both fields. A cross-domain proposal needs two papers. A disagreement needs both passages from an active candidate or confirmed comparison decision. Version checks withhold older source evidence if it is superseded.
- Prior-art logs record the exact investigator-entered query, database, execution date, optional year bounds, inclusion criteria, coverage limits, counts and screened work. Local search runs on eligible project PDF text, records its actual scope and returns up to ten candidate passages for human screening. External searches are researcher-entered logs with optional linked works. The application does not send their queries to external services.
- Review decisions are append-only and bind to the evidence and search state. A new search, a changed screening state or unavailable local evidence can supersede an earlier review. The default novelty state is **unverified**. Empty or unscreened searches do not justify scope support. An overlap decision needs a screened overlap item. Scoped support needs current evidence, two screened database scopes including an externally recorded search, linked prior work, minimum scores in all rubric dimensions, an explicit scope and acknowledgment of limits.

## Review rubric

Score each dimension as 0 when insufficient, 1 when adequate within the stated scope, or 2 when strong within that scope. **Relevance** assesses how directly the proposed question addresses the cited issue. **Feasibility** assesses data access, the proposed experiment and its cost. **Evidence coverage** assesses whether the cited passages support the motivation and acknowledge limitations. **Prior-art review** assesses the traceability of searches, coverage and screening outcomes. The scores are reviewer judgments and are not probabilities of novelty.

## Verification

| Check | Result |
|---|---|
| PostgreSQL migration | Isolated Phase 6 schema upgraded to revision 0006. Alembic reported no pending schema changes. |
| Automated software checks | Twenty-seven passed, including four Phase 7 checks. Covered zero hits and insufficient evidence, current disagreement anchors, project scope, screening count validation, deliberate scope support, explicit overlap, stale reviews and revoked local text. |
| Browser at 390 px and Docker Compose | Created a proposal from reviewed PDF evidence, observed that zero hits left novelty unverified, screened a local result, recorded an external fixture search, and saved an explicitly scoped review. The mobile viewport had no horizontal overflow or page exceptions. |
| Scientific benchmark | The test proposals and external search logs were synthetic. Independent two-reader adjudication across the proposed real-paper candidate set has not been run. |

The initial workflow keeps proposals immutable and allows creating a new proposal when evidence changes. Local screening is saved once per search log. A repeated search creates a new log with its own scope. The browser records one external reference per log, while the API accepts up to ten. Local search logs intentionally retain query text as part of the investigator's prior-art record. Generic Phase 5 traces still omit queries and excerpts. Scoped support is a statement about recorded coverage and does not establish absence of prior work.
