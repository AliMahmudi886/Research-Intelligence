# Phase 2 gate — Scientific metadata and library

2 December 2026. **Passed for the local metadata workflow.** The app was exercised with a native Windows Python and Node runtime and an isolated PostgreSQL 16 container. The full Compose image build remains unverified on this machine because Docker's registry requests for the Python base image failed.

## Delivered

- Project dashboard with creation, editing and persisted research questions and inclusion criteria. A loopback-only browser endpoint proxies an authenticated API.
- Public Crossref title/keyword search, DOI lookup, query-scoped pagination, response caching, paced requests and typed provider failures. Rechecks use the DOI record and, separately, Crossref notices that update that DOI.
- Three reproducible ACL metadata candidates with original identifiers and rights notes. The application stores no candidate article PDFs or abstracts; publisher links remain available.
- Source observations and field provenance, compatibility-based DOI linking and a review-required response on source type conflict. Notice refresh failures preserve earlier observations. A review queue, advanced reconciliation and scheduled refresh are later work.
- Project-scoped metadata library, reading lists, bookmarks, inclusion screening and publisher links.

## Verification

| Check | Result |
|---|---|
| PostgreSQL migration and Alembic schema check | Passed against an isolated PostgreSQL 16 instance. |
| Six connector and API tests | Passed. Covered DOI normalization, partial/malformed results, pagination, caching, 429/timeout, concurrent idempotent import, compatible linking, preprint separation, conflicting versions, lists, update notice partial failure and cross-project denial. |
| Live Crossref contract | The FactCC DOI resolved through the app and merged with its ACL candidate. Two pages of live keyword search returned eight items each, with different leading DOIs. |
| Browser at 390 px viewport | Passed sign-in, project creation, ACL save, live Crossref DOI lookup and merge, source inspection, list, bookmark, screening, reload and sign-out. No horizontal overflow or page exceptions in this flow. |
| Web production build and dependency check | Next.js build and TypeScript check passed. The npm production dependency audit reported zero known vulnerabilities at the time checked. |
| Compose | Configuration validation passed. Pulling the Python base failed with 403 or a TLS timeout across tested registries; full Compose startup was not verified. |

The ACL selection here is a metadata seed. Per-item document rights, a frozen full-text benchmark corpus and PDF parsing are carried into later gates. The provider tests use public access and synthetic failure inputs. They do not measure comprehensive discovery coverage, historical correction recall or general scientific accuracy.
