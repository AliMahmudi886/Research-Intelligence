# Phase 4 gate — Structured evidence and review

2 December 2026. **Implemented for the bounded local workflow.** Evaluation on a rights-cleared publication corpus is pending. The extractor runs in-process with deterministic English field-label rules over authorized PDF passages. It sends no research text to a model or network service.

## Delivered

- Eight fields: research objective, method, dataset, sample size, protocol, baseline, metric result and limitation. Exact-text candidates remain pending review. Ambiguous options, incomplete input and unassessed fields have distinct states.
- Extractor/parser/schema versions, ordered input digest, document SHA-256, source notice digest and per-run inspection boundaries. Each proposal links to an immutable PDF passage, page number and passage hash. Repeating extraction with the same input and source notices returns the existing result.
- Explicit decisions with attribution, rationale and cited passages, including researcher-supplied quotes. Exact anchors, supporting text, metric units and attribution are checked before accepting. A small set of explicit qualifiers and citation cues blocks obvious omissions. The reviewer determines what the quoted passage means.
- Reviewed summary uses the latest accepted decision per field. A changed decision preserves earlier history. A newer readable parse or document revision, or an observed source update, withholds prior values from the current summary. A failed PDF upload does not supersede readable evidence. A retraction or withdrawal notice blocks acceptance. Notices remain in the audit history when a later provider response omits them.
- Scientific evidence panel in the PDF reader generates proposals, opens their source page and highlighted region, records decisions and opens historical evidence.

## Verified controls and limitations

| Check | Result |
|---|---|
| PostgreSQL migration | Isolated Phase 3 schema upgraded to revision 0003. Alembic reported no pending schema changes. |
| Automated software checks | Fifteen tests passed, including five Phase 4 cases and ten earlier regression tests. Covered cross-project denial, foreign and corrupted anchors, unsupported values, exact units, qualifier retention, explicit attribution, ambiguous table results, incomplete scopes, concurrent review conflicts, correction and retraction, and read-only prior runs. |
| Small synthetic check | Eight expected labeled fields out of eight were proposed with matching excerpts and hashes in one authored fixture. Two deliberately ambiguous proposals were classified as ambiguous and withheld from the summary. These counts describe the synthetic checks only. |
| Browser at 390 px and Docker Compose | The full file-to-review flow passed: proposals stayed out of the summary until accepted, a mismatched unit was rejected, the reviewed citation opened the highlighted PDF passage, and a later rejection removed the value while preserving both decisions. |
| Corpus qualification | A fresh direct check of the FactCC publisher PDF timed out. Phase 3's other publisher PDF attempts and per-item rights status are recorded in [the Phase 3 gate](PHASE_3_GATE.md). No held-out publication benchmark or independent domain review was completed. |

The initial extractor only proposes lines with explicit labels. Candidate generation does not associate separate table cells or infer unlabeled fields. Missing unit, mixed values, ambiguous table context and incomplete scope remain review decisions. The inspected input is capped at 5,000 passages per run. A “not reported” decision is scoped to the inspected material and requires a complete parse within that limit. Source notice handling is conservative and does not adjudicate reinstatement. These results establish application behavior on synthetic data and leave real-corpus coverage and scientific accuracy open.
