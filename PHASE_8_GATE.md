# Phase 8 gate — Literature review and approved exports

2 December 2026. **Implemented for the core local workspace.** Project and library management, PDF reading, reviewed evidence and the literature writing/export flow can be exercised in one workspace.

## Delivered

- **Project notes** can be created, reopened and edited. Version checks prevent accidental overwrite from a stale browser view.
- **Literature review** captures investigator-authored text and ordered citations. A citation can use allowed bibliographic metadata or a current reviewed PDF passage. Draft revisions are immutable. The workspace shows the saved preview, revision number, digest, source status and approval history. A new edit creates an unapproved revision.
- Each approval identifies the current revision, its SHA-256 digest and the authenticated authorizing actor. The explicit rights attestation applies to the saved preview. Markdown download checks the revision, approval and current source state again. Changed source rights, corrections, retractions or superseded passages invalidate the affected export.
- Markdown includes escaped authored text and numbered references with portable source links when available. Passage references include page number and a link that reopens the local workspace. The renderer does not copy PDF excerpts into the file. Library BibTeX follows bibliographic access rules and is available independently of draft approval. Export audit rows record actor, format, successful output hash and revision when applicable.

## Verification

| Check | Result |
|---|---|
| PostgreSQL migration | Isolated Phase 7 schema upgraded to revision 0007. Alembic reported no pending schema changes. |
| Automated software checks | Thirty-one passed, including four Phase 8 checks. Covered stale edits, scoped notes and citations, incorrect hashes, explicit approval, prior-revision blocking, changed source status and rights, bibliography eligibility and output audit. |
| Browser at 390 px and Docker Compose | Created and edited a note, downloaded library BibTeX, attached reviewed PDF evidence, approved a saved draft, downloaded Markdown, and verified that editing made the next revision unapproved. No horizontal overflow or page exceptions in this flow. |
| BibTeX import smoke | Pybtex 0.26.1 parsed an exported UTF-8 entry with two authors, a non-ASCII name, TeX punctuation, venue, year and DOI. Desktop reference-manager import remains unverified. [Pybtex parsing API](https://docs.pybtex.org/api/parsing.html) |

This phase implements the Markdown and BibTeX core. RIS/CSV, desktop reference-manager synchronization, PDF rendering, additional document formats, and separate collaborative roles remain future increments. Passage links target the configured local workspace and remain access-controlled. Bibliographic DOI links can be opened independently.
