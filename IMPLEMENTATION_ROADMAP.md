# Research Intelligence — Implementation roadmap

Phase 1 design, 2 December 2026. Workspace inspection found an empty folder without Git or project instructions. This phase produces six design files. The phase gate requires explicit owner approval before Git/application scaffolding, installation, paid or credentialed calls, provisioning or deployment. Proposed effort is in engineer-days for one experienced full-stack research software engineer. Reviewer time, procurement and waiting for decisions are separate.

## Sequenced backlog and gates

P0 items prove the full evidence and review workflow. P1 items extend the reviewed experience. P2 items depend on demonstrated demand or system measurements. Begin each phase by freezing acceptance conditions and fixtures. At every exit gate record shipped scope, versions, tests, failures, open verification and pass/fail. Resolve failed gates before advancing. Build thin UI slices alongside the corresponding backend, with authorization, provenance, retries and denial-path tests from their first entry points.

| Phase / effort | Prioritized work and dependency | Acceptance and test coverage |
|---|---|---|
| 1 — design | P0 inspect, feasibility, requirements, architecture, flows, benchmark, security and economics. | Six coherent docs, source checks distinguished from documentation and explicit owner approval pending. |
| 2 — metadata / 6–10 days | P0 initialize approved repo/Compose skeleton, session/scope, project and inclusion criteria, Dashboard and global search, Crossref and frozen ACL manifest format, canonical metadata/IDs/rights, library/lists and bookmarks. | Public endpoint contract, fixtures and one curated path. Idempotent import, conflicting source values, version split versus merge, pagination, throttle/cache/stale status, partial failure and cross-project denial verified. Metadata-only items retain citation and list access. |
| 3 — reading / 8–14 days | P0 authorized PDF, quarantined parsing, durable worker, PDF reading, page anchors, status and passage annotations. P1 evaluate GROBID or pypdf fallback against failed cases. Depends on scoped metadata. | Multiple reviewed layout types link to correct page/box, malformed/image-only cases surface partial/failure, restart tests and retry/reprocess preserve old anchors. Review per-item rights and reproducibility manifest. |
| 4 — extraction / 6–12 days | P0 schema and run provenance, heuristic/manual first pass for evidence fields, reviewed paper summaries and correction propagation. P1 optional local extractor benchmark. Depends on stable anchors. | Benchmarked field/missing-state checks include units, attribution, table context, model invalid-output cases and extractive validation. No reviewer-free promotion of uncertain claims. |
| 5 — search and answers / 7–12 days | P0 scoped lexical baseline and extractive Assistant, search/answer trace. P1 optional dense/hybrid/reranking or structured model generation only if gates support it. | Frozen answerable/partial/unanswerable suite, citation integrity and support, malicious-content inertness, scope/caches and latency. Run lexical baseline first. |
| 6 — comparison and graph / 8–15 days | P0 comparison matrix and provenance, pairwise comparability and review; thin relational graph and scoped explorer for citation paths, chronology and author/topic/dataset/method or disputed finding views. P1 advanced filters/traversal. | Equal and noncomparable pairs, covered fields and real source cards, no invalid ranking, duplicate/revision edge integrity and reviewed contradictions. Measure bounded graph queries. |
| 7 — opportunities / 5–9 days | P1 bounded opportunity workflow, prior-art search logs, confidence/novelty status and opportunity explorer. Depends on reviewable claims and graph. | Reviewed proposals with scoped search and evidence or explicit insufficiency. Expert rubric and no unsupported novelty from missing hits. |
| 8 — complete workspace / 9–16 days | P0 fuller Dashboard, Library, Detail, projects, settings, notes and Literature Review Workspace. P0 revision approval and Markdown/BibTeX export. P1 RIS/CSV, citation manager and experiment plans; PDF only with rights-aware renderer; additional formats DOCX, HTML, JATS XML, Markdown and TXT behind separate acceptance checks. | End-to-end reproducible MVP, user approval of exact draft hash, edit/rights/correction invalidate export eligibility, export compatibility smoke test against a reference manager for BibTeX/RIS, accessibility and mobile reading. Any advanced format can ship in a later increment with a narrow scope and an explicit format gate. |
| 9 — verification / 8–15 days | P0 consolidate benchmarks, performance and security, restore/deletion verification and playbook. P1 OCR on suitable scans; compare fallback parsers and retrieval candidates if baseline evidence indicates deficits. | Publish measured denominators, configurations & limitations. Gate citation, evidence, comparability and isolation per methodology, validate parser time and resource caps, repeat backup restore/deletion drills. |
| 10 — handover / 5–10 days | P0 pinned Docker demo, safe demo data and clean-machine setup, API docs, README, screenshots/recording and recovery instructions. Internal or public profile subject to separate approvals. | Rebuild and restore from clean environments; confirm demo workflow, API docs, tests, benchmark materials and results. README covers configuration, sample data, model/provider policy, evaluation command, limitations and backup/restore. |

First full MVP flow closes at the initial Phase 8 gate; Phases 6–7 scope graph/opportunities to their smallest verifiable slice. Estimate 62–113 engineer-days for Phases 2–10, conditional on a text-native corpus, small local deployment, an available domain reviewer, constrained feature depths and fast feedback. Add 40–80 combined domain-review hours initially for selection, rights checks, paired labels and adjudication, then 8–20 hours per material evaluation update. Engineering estimates exclude building a robust OCR/layout engine or training a new foundation model. Reserve 20–30% schedule contingency if corpus license/anchor QA or pilot onboarding requires rework. Simultaneous institutional tenancy, real-time collaboration, broad/full discovery, unrestricted document-fetching, hosted multi-region deployments and an enterprise review registry are out of baseline. Graph DB and additional search/queue infrastructure are measurement-triggered. External publishing remains separately authorized.

## Monthly cost scenarios

USD planning ranges as of 2 December 2026, excluding taxes. Hosted infrastructure figures are estimates, with no vendor selected or quote obtained. Pinned dependencies, model hardware, regional prices and corpus profile can change them. OCR values below describe later optional capacity planning. The local demo uses existing hardware and no external model.

| Driver | Local demo | Internal pilot | Production planning case |
|---|---:|---:|---:|
| Active users/month | 1 | 15 | 200 |
| Discovered metadata records/month | 500 | 5,000 | 100,000 |
| Documents ingested/month | 30 | 300 | 5,000 |
| Pages per doc / OCR share | 15 / 0% | 20 / 5% | 20 / 10% |
| OCR pages/month | 0 | 300 | 10,000 |
| Search actions/month | 100 | 2,000 | 40,000 |
| Optional model requests/month | 0 | 1,000 | 15,000 |
| Input/output tokens/month at 4k/600 per request | 0 / 0 | 4M / 0.6M | 60M / 9M |
| Live growth at 5 MB per retained doc incl. derivatives | ~0.15 GB/month | ~1.5 GB/month | ~25 GB/month |
| Illustrative live disk + backup allowance after six months | 5 + 10 GB | 25 + 50 GB | 200 + 400 GB |
| Infrastructure incl. DB, worker, disk, backup, monitoring | $0 incremental hosting | $40–150 | $300–1,500 |
| Connector fees in baseline | $0 | $0 | $0 if quotas/coverage hold |
| Optional model token cost, example tariff | $0 | $3.50 | $52.50 |
| Human maintenance/review, monthly planning | 1–3 h | 8–20 h | 40–120 h |

Illustration uses a documented uncached reference rate of $0.50 per million input and $2.50 per million output tokens (GPT-6.1 Terra on date checked), yielding $0.0035 per 4k/600-token request. This is a cost reference only. Actual costs include reprocessing/validation calls, token-length variability, retries and selected provider terms. Keep model usage zero until approved. Human labor at an illustrative $50/hour adds $50–150, $400–1,000 and $2,000–6,000 respectively beyond hosting/tokens; a real budget needs local salary or contract rates. [Official model pricing](https://developers.openai.com/api/docs/pricing).

Scale approximate CPU by parsed pages plus OCR pages times respective CPU-seconds/page (measure before quoting), index and storage by retained original/derived size plus backup copies, and model charges linearly by actual token totals at a fixed selected tariff. Doubling pilot documents with fixed proportions adds ~1.5 GB/month and ~300 OCR pages/month. Doubling pilot model usage adds ~$3.50 at the reference tariff. Discovery requests scale with unique misses, endpoint mix, pages and refreshes. Capacity planning budgets separate initial import, peak-hour bursts and periodic refresh. Current provider terms and optional paid connector triggers are in [source strategy](DATA_SOURCE_STRATEGY.md).

## Risk register

| Risk | Likelihood / impact | Mitigation and verification | Residual uncertainty |
|---|---|---|---|
| False citation support | High / critical | Exact anchors/hash/scope, claim-level human gold review, abstain gate. | Edge cases outside benchmark. |
| Layout/OCR failures | High / high | Stratified PDF+scan fixtures, per-page uncertainty and fallback comparison. | Domains, new layouts and equations. |
| Incorrect merges | Medium / high | Namespace and compatible version rule, reversible review, identifier conflict and correction fixtures. | Incomplete identifiers and producer errors. |
| Misleading comparisons | High / high | Protocol completeness, comparability guard, adjudicated pairs and attribution checks. | Hidden differences in methods and data. |
| Unsupported novelty | High / high | Default unverified, persistent prior-art search and expert gate. | Literature coverage beyond known search bounds. |
| Incomplete discovery | High / high | ACL recall with denominator and manual precision check, visible scope and test secondary connector decision. | Provider blind spots and multilingual bias. |
| Third-party access/rights changes | Medium / high | Contract snapshots, public-call fallback, rate/failure drills and scoped rights rechecks. | No provider SLA assumed; affected budgets can change. |
| Private data exposure | Medium / critical | ACL tests, isolated workers, restricted egress, deletion/restore and injection fixtures. | Shared operators, deployment errors and third parties. |
| Evaluation bias or overfitting | High / high | Freeze splits before tuning, independent adjudication, report uncertainty and failure strata. | Narrow single-domain pilot and model pretraining overlap. |
| Cost/schedule growth | Medium / high | Thin gates, review budget and workload caps, measure scaling before provision. | Reviewer availability, complex documents and production scale. |

## Owner decisions

1. Approve Phase 2 kickoff and repository initialization within this workspace after reviewing these six files.
2. Confirm initial researcher/domain, English scope and ACL 20–30-paper profile, including per-item rights review for any redistribution.
3. Confirm Crossref public as the initial live provider, ACL manifest for the demo, and the proposed thresholds for considering a secondary connector.
4. Confirm the local-first single-user architecture and text-native PDF-only MVP. Confirm extractive answers as default and keep external-model processing and hosting behind specific approvals.
5. Confirm benchmark scope, proposed release gates, assigned domain reviewers and tolerance for the estimated engineering/review effort. Decisions on credentialed APIs, paid services, multi-user access, deployment or publishing can wait for a ready proposal.
