"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import type { Anchor } from "./document-reader";

const fields = {
  objective: "Research objective", method: "Method", dataset: "Dataset", sample_size: "Sample size",
  protocol: "Evaluation protocol", baseline: "Baseline", metric_result: "Metric result", limitation: "Limitation",
};
type Field = keyof typeof fields;
type Outcome = "accepted" | "not_reported" | "unavailable" | "ambiguous" | "rejected";
type Citation = { id: string; page: number; sha256: string; excerpt: string };
type Candidate = { value: string; evidence: Citation };
type Metric = { label: string; number: string; unit: string };
type Decision = {
  revision: number; outcome: Outcome; value: string | null;
  attribution: "author_reported" | "cited_work" | null;
  attributed_to: string | null; metric: Metric | null; evidence: Citation[]; reason: string;
};
type Extraction = {
  id: string; engine: string; schema_version: string;
  scope: { passage_count: number; page_count: number; unavailable_pages: number; complete: boolean };
  proposals: Record<Field, { state: string; candidates: Candidate[] }>;
  history: Partial<Record<Field, Decision[]>>;
  summary: Partial<Record<Field, Decision>>;
  stale_reasons: string[]; source_notice_count: number; retracted: boolean;
};
type EvidenceRuns = { current_input: boolean; retracted: boolean; runs: Extraction[] };
type SelectedPassage = { id: string; excerpt: string };

const labels: Record<string, string> = {
  needs_review: "Needs review", unassessed: "Unassessed", ambiguous: "Ambiguous", unavailable: "Unavailable",
  accepted: "Accepted", not_reported: "Not reported in inspected scope", rejected: "Rejected",
};
const errors: Record<string, string> = {
  extraction_input_superseded: "This PDF revision or parse is superseded. Open the current run.",
  extraction_stale: "This extraction is superseded. Refresh and use a current run.",
  review_revision_conflict: "A newer decision already exists. Refresh and review it.",
  invalid_evidence_anchor: "The evidence must point to a valid passage in this PDF run.",
  unsupported_value: "Use a value quoted exactly in a linked passage.",
  unsupported_attribution: "The linked evidence must identify the cited work.",
  qualifier_omitted: "Include the source's qualifying or negative wording in the quote.",
  cited_work_attribution_required: "This passage attributes the finding to another work. Record that attribution.",
  explicit_metric_required: "A metric result needs an explicit label, number and unit.",
  metric_not_bound: "The label, number and unit must occur together in the quoted value.",
  metric_context_ambiguous: "The result has unresolved table, qualifier or multi-number context.",
  inspected_scope_incomplete: "This parse is incomplete. Use Unavailable or Ambiguous.",
  source_update_ack_required: "Acknowledge the source notice before accepting this field.",
  source_retracted: "A retraction or withdrawal notice blocks acceptance.",
};

async function send<T>(url: string, method = "GET", data?: object): Promise<T> {
  const response = await fetch(url, {
    method, cache: "no-store",
    headers: data ? { "Content-Type": "application/json" } : undefined,
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(errors[result?.detail] || "The evidence request could not be completed. Check the decision fields.");
  }
  return result as T;
}

function sourceLink(base: Omit<Anchor, "passage">, id: string) {
  return "/?" + new URLSearchParams({ ...base, passage: id });
}

export default function EvidenceReview({ endpoint, base, passage, sourceRevision }: {
  endpoint: string; base: Omit<Anchor, "passage">;
  passage?: SelectedPassage; sourceRevision: string;
}) {
  const url = endpoint + "/evidence";
  const [results, setResults] = useState<EvidenceRuns>();
  const [selectedId, setSelectedId] = useState("");
  const [field, setField] = useState<Field>("objective");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const requestId = useRef(0);

  async function load() {
    const id = ++requestId.current;
    try {
      const current = await send<EvidenceRuns>(url);
      if (id === requestId.current) setResults(current);
    } catch (error) {
      if (id === requestId.current) setError(error instanceof Error ? error.message : "Evidence could not be loaded.");
    }
  }

  useEffect(() => {
    void load();
    function onFocus() { void load(); }
    window.addEventListener("focus", onFocus);
    return () => { ++requestId.current; window.removeEventListener("focus", onFocus); };
    // A source check in the parent changes this revision and invalidates the displayed summary.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, sourceRevision]);

  const record = results?.runs.find(run => run.id === selectedId) || results?.runs[0];
  const previous = record?.history[field]?.[0];

  async function update(operation: () => Promise<Extraction>) {
    ++requestId.current;
    setError("");
    setBusy(true);
    try {
      const row = await operation();
      ++requestId.current;
      setResults(current => ({
        current_input: true, retracted: row.retracted,
        runs: [row, ...(current?.runs || []).filter(run => run.id !== row.id)],
      }));
      setSelectedId(row.id);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Evidence could not be updated.");
      void load();
    } finally { setBusy(false); }
  }

  return <section className="evidence-review" aria-label="Scientific evidence">
    <h3>Scientific evidence</h3>
    <div className="actions">
      <button type="button" className="outline" disabled={busy || !results?.current_input}
        onClick={() => update(() => send(url, "POST"))}>Generate field proposals</button>
      <button type="button" className="outline" disabled={busy} onClick={() => load()}>Refresh evidence</button>
    </div>
    {error && <p role="alert" className="message">{error}</p>}
    {results && !results.current_input && <p role="status">This parse is historical. Its decisions remain inspectable.</p>}
    {record && <>
      {results && results.runs.length > 1 && <label>Extraction run
        <select aria-label="Extraction run" value={record.id} onChange={event => setSelectedId(event.target.value)}>
          {results.runs.map((run, index) => <option value={run.id} key={run.id}>
            {results.runs.length - index} · {run.engine}{run.stale_reasons.length ? " · Historical" : ""}
          </option>)}
        </select>
      </label>}
      <p className="muted">{record.scope.passage_count} inspected passages · {record.scope.page_count} PDF pages
        {record.scope.complete ? "" : " · Incomplete inspected scope"}</p>
      {record.retracted ? <p role="status">A publisher-source retraction or withdrawal notice blocks acceptance.</p>
        : record.source_notice_count > 0 && <p role="status">Publication update notice recorded. Inspect source records before accepting.</p>}
      {record.stale_reasons.length > 0 && <p role="status">Historical extraction. Its reviewed values are withheld from the current summary.</p>}
      <h4>Reviewed summary</h4>
      {Object.keys(record.summary).length ? <ul className="review-summary">
        {(Object.entries(record.summary) as [Field, Decision][]).map(([field, decision]) => <li key={field}>
          <strong>{fields[field]}</strong> · {decision.value}
          <small>{decision.attribution === "cited_work" ? "Cited work · " + decision.attributed_to : "Author-reported"}
            {" · "}{decision.evidence.map(citation => <a key={citation.id} href={sourceLink(base, citation.id)}>
              Page {citation.page}
            </a>)}</small>
        </li>)}
      </ul> : <p>No accepted values in the current summary.</p>}
      <label>Scientific field<select aria-label="Scientific field" value={field}
        onChange={event => setField(event.target.value as Field)}>
        {Object.entries(fields).map(([name, text]) => <option key={name} value={name}>{text}</option>)}
      </select></label>
      <p>Proposal · {labels[record.proposals[field].state]}</p>
      {previous && <details>
        <summary>Review history ({record.history[field]?.length})</summary>
        <ol>
          {record.history[field]?.map(decision => <li key={decision.revision}>
            {labels[decision.outcome]} · {decision.reason}{decision.value && " · " + decision.value}
            {decision.evidence.map(citation => <small key={citation.id}>
              <a href={sourceLink(base, citation.id)}>Page {citation.page}</a>
            </small>)}
          </li>)}
        </ol>
      </details>}
      <ReviewForm key={record.id + field + (previous?.revision || 0)} field={field} record={record}
        previous={previous} base={base} passage={passage} busy={busy} submit={data => update(() =>
          send(url + "/" + record.id + "/reviews/" + field, "POST", data)
        )} />
    </>}
  </section>;
}

function ReviewForm({ field, record, previous, base, passage, busy, submit }: {
  field: Field; record: Extraction; previous?: Decision; base: Omit<Anchor, "passage">;
  passage?: SelectedPassage; busy: boolean; submit: (data: object) => void;
}) {
  const [outcome, setOutcome] = useState<Outcome>(previous?.outcome || (record.retracted ? "ambiguous" : "accepted"));
  const [value, setValue] = useState(previous?.value || "");
  const [attribution, setAttribution] = useState<Decision["attribution"]>(previous?.attribution || null);
  const [selected, setSelected] = useState<SelectedPassage[]>(previous?.evidence || []);
  const accepted = outcome === "accepted";
  const isHistorical = record.stale_reasons.length > 0;

  function add(item: SelectedPassage, quoted: string) {
    const alreadySelected = selected.some(entry => entry.id === item.id);
    if (!alreadySelected && selected.length >= 5) return;
    if (!alreadySelected) setSelected([...selected, item]);
    if (quoted.length <= 500) setValue(quoted);
  }

  function sendReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const text = (name: string) => String(data.get(name) || "");
    submit({
      expected_revision: previous?.revision || 0, outcome, reason: text("reason"),
      value: accepted ? value : null, attribution: accepted ? attribution : null,
      attributed_to: accepted && attribution === "cited_work" ? text("attributed_to") : null,
      metric: accepted && field === "metric_result" ?
        { label: text("metric"), number: text("number"), unit: text("unit") } : null,
      passage_ids: selected.map(item => item.id),
      acknowledge_source_update: Boolean(data.get("acknowledge")),
    });
  }

  return <form className="evidence-form" onSubmit={sendReview}>
    {record.proposals[field].candidates.map(candidate => <div key={candidate.evidence.id} className="evidence-option">
      <p>{candidate.value}</p>
      <div className="actions">
        <a href={sourceLink(base, candidate.evidence.id)}>Source page {candidate.evidence.page}</a>
        <button type="button" className="outline" disabled={isHistorical || busy}
          onClick={() => add(candidate.evidence, candidate.value)}>Use proposal</button>
      </div>
    </div>)}
    <fieldset disabled={busy || isHistorical}>
      <legend>Review decision</legend>
      <label>Outcome<select aria-label="Outcome" value={outcome} onChange={event => setOutcome(event.target.value as Outcome)}>
        <option value="accepted" disabled={record.retracted}>Accept quoted value</option>
        <option value="not_reported" disabled={!record.scope.complete}>Not reported in inspected scope</option>
        <option value="unavailable">Unavailable</option><option value="ambiguous">Ambiguous</option>
        <option value="rejected">Reject proposed value</option>
      </select></label>
      {accepted && <>
        <label>Exact quoted value<textarea value={value} onChange={event => setValue(event.target.value)} maxLength={500} required /></label>
        <label>Attribution<select aria-label="Attribution" value={attribution || ""} required
          onChange={event => setAttribution((event.target.value || null) as Decision["attribution"])}>
          <option value="" disabled>Choose attribution</option>
          <option value="author_reported">Author-reported</option><option value="cited_work">Attributed to other work</option>
        </select></label>
        {attribution === "cited_work" && <label>Cited work as written
          <input name="attributed_to" maxLength={500} defaultValue={previous?.attributed_to || ""} required />
        </label>}
        {field === "metric_result" && <>
          <label>Metric label<input name="metric" maxLength={80} defaultValue={previous?.metric?.label} required /></label>
          <label>Reported number<input name="number" maxLength={24} defaultValue={previous?.metric?.number} required /></label>
          <label>Reported unit<input name="unit" maxLength={30} defaultValue={previous?.metric?.unit} required /></label>
        </>}
        {record.source_notice_count > 0 && <label className="check"><input type="checkbox" name="acknowledge" required />
          I reviewed the publication update notice.
        </label>}
      </>}
      {passage && <button className="outline" type="button" onClick={() => add(passage, passage.excerpt)}>Use selected passage</button>}
      {selected.length > 0 && <ul>{selected.map(item => <li key={item.id}>
        <a href={sourceLink(base, item.id)}>{item.excerpt}</a>{" "}
        <button type="button" className="outline" onClick={() => setSelected(current => current.filter(entry => entry.id !== item.id))}>
          Remove evidence
        </button>
      </li>)}</ul>}
      <label>Review rationale<textarea name="reason" maxLength={1000} defaultValue={previous?.reason} required /></label>
      <button disabled={accepted && !selected.length}>Save evidence decision</button>
    </fieldset>
  </form>;
}
