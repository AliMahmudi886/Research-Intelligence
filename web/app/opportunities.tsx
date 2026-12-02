"use client";

import { FormEvent, useEffect, useState } from "react";

type Option = { id: string; label: string };
type EvidenceRef = { paper_id: string; field: string; passage_id: string; page: number; excerpt: string };
type Source = { paper_id: string; document_id: string; run_id: string; page: number; excerpt: string };
type Candidate = Source & { passage_id: string; title: string | null };
type Passage = Source & { id: string; field: string; paper_title: string | null };
type Summary = { id: string; title: string; basis: string };
type PriorItem = { relation: string; notes: string; title?: string; url?: string; passage_id?: string };
type Log = { id: string; kind: string; usable: boolean;
  search: { database: string; query: string; executed_on: string; retrieved: number; inclusion: string;
    coverage_limits: string; year_from: number | null; year_to: number | null;
    scope?: { searchable_papers: number; selected_papers: number } };
  screening: { screened: number; related: number; items: PriorItem[] } | null; candidates: Candidate[];
};
type Review = { revision: number; outcome: string; rationale: string; reviewed_scope?: string; superseded: boolean };
type Detail = { id: string; proposal: Record<string, string>; evidence: Passage[]; evidence_current: boolean;
  novelty_state: string; snapshot: string; latest_revision: number; current_review: Review | null;
  history: Review[]; searches: Log[];
};
const basis = {
  reported_limitation: "Reported limitation", disagreement: "Reviewed disagreement",
  underexamined_condition: "Condition to investigate", cross_domain: "Cross-domain transfer",
  method_dataset: "Method and dataset pairing",
};
const proposalFields = {
  title: "Proposal title", question: "Testable question", hypothesis: "Hypothesis",
  experiment: "Validation experiment", outcome_measure: "Outcome measure",
  data_access: "Data and access needed", feasibility_costs: "Feasibility and costs", limitations: "Limitations",
};
const statuses: Record<string, string> = {
  unverified: "Novelty unverified", scoped_support: "Support within the reviewed scope",
  prior_art_overlap: "Prior-art overlap recorded", insufficient_evidence: "Insufficient evidence",
  needs_revision: "Needs revision",
};
const errors: Record<string, string> = {
  proposal_reviewed_evidence_required: "Choose current reviewed passages that support this proposal basis.",
  opportunity_review_conflict: "The evidence or search log changed. Reopen this proposal.",
  proposal_evidence_superseded: "The linked evidence was superseded. Create a proposal using current material.",
  review_scope_rubric_required: "Record the reviewed scope, acknowledge its limits and score each criterion at least 1.",
  documented_prior_art_required: "Scoped support requires two screened sources, including an external database, and linked prior work.",
  overlap_blocks_scoped_support: "Recorded overlap needs resolution before you can record scoped support.",
  prior_art_overlap_evidence_required: "Screen and link a prior work item as overlapping.",
  prior_art_candidate_unavailable: "The candidate is unavailable or belongs to a newer document revision.",
};

async function send<T>(url: string, data?: object): Promise<T> {
  const response = await fetch(url, {
    method: data ? "POST" : "GET", headers: data ? { "Content-Type": "application/json" } : undefined,
    body: data ? JSON.stringify(data) : undefined, cache: "no-store",
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) throw new Error(errors[result?.detail] || "The opportunity request could not be completed. Check the fields.");
  return result as T;
}

function sourceLink(project: string, source: Source, id: string) {
  return "/?" + new URLSearchParams({
    project, paper: source.paper_id, document: source.document_id, run: source.run_id, passage: id,
  });
}
function text(form: FormData, key: string) { return String(form.get(key) || ""); }

export default function Opportunities({ project, papers }: { project: string; papers: Option[] }) {
  const endpoint = "/v1/projects/" + project + "/opportunities";
  const [list, setList] = useState<Summary[]>([]);
  const [active, setActive] = useState<Detail>();
  const [create, setCreate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    send<Summary[]>(endpoint).then(rows => { if (!cancelled) setList(rows); })
      .catch(error => { if (!cancelled) setError(error.message); });
    return () => { cancelled = true; };
  }, [endpoint]);

  async function action(path: string, data?: object, newItem = false) {
    setBusy(true);
    setError("");
    try {
      const row = await send<Detail>(endpoint + path, data);
      setActive(row);
      if (newItem) {
        setList(current => [{ id: row.id, title: row.proposal.title, basis: row.proposal.basis }, ...current]);
        setCreate(false);
      }
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="panel comparison-panel opportunity-panel" aria-label="Research opportunities">
    <h2>Research opportunities</h2>
    <div className="actions">
      {list.length > 0 && <label>Proposal<select aria-label="Opportunity proposal" disabled={busy}
        value={active?.id || ""} onChange={event => {
          if (event.target.value) { setCreate(false); void action("/" + event.target.value); }
          else setActive(undefined);
        }}><option value="">Choose a proposal</option>
        {list.map(row => <option value={row.id} key={row.id}>{row.title}</option>)}
      </select></label>}
      {active && <button type="button" className="outline" disabled={busy}
        onClick={() => action("/" + active.id)}>Refresh proposal</button>}
      <button type="button" className="outline" aria-expanded={create} disabled={busy || !papers.length}
        onClick={() => setCreate(!create)}>{create ? "Close proposal form" : "New research proposal"}</button>
    </div>
    {!papers.length && <p>Save a paper and review its evidence to create a proposal.</p>}
    {error && <p role="alert" className="message">{error}</p>}
    {create && <ProposalForm endpoint={endpoint} papers={papers} busy={busy} submit={data => action("", data, true)} />}
    {active && <ProposalDetail key={active.id} project={project} item={active} busy={busy}
      submit={(path, data) => action("/" + active.id + path, data)} />}
  </section>;
}

function ProposalForm({ endpoint, papers, busy, submit }: {
  endpoint: string; papers: Option[]; busy: boolean; submit: (data: object) => void;
}) {
  const [paper, setPaper] = useState("");
  const [options, setOptions] = useState<EvidenceRef[]>([]);
  const [choice, setChoice] = useState("");
  const [refs, setRefs] = useState<EvidenceRef[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    setOptions([]); setChoice(""); setError("");
    if (paper) send<EvidenceRef[]>(endpoint + "/evidence-options?" + new URLSearchParams({ paper_id: paper }))
      .then(rows => { if (!cancelled) setOptions(rows); }).catch(error => { if (!cancelled) setError(error.message); });
    return () => { cancelled = true; };
  }, [endpoint, paper]);

  function submitForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    submit({ ...Object.fromEntries(Object.keys(proposalFields).map(key => [key, text(form, key)])),
      basis: text(form, "basis"), evidence: refs.map(({ paper_id, field, passage_id }) => ({ paper_id, field, passage_id })),
    });
  }

  return <form className="opportunity-form" onSubmit={submitForm}>
    <label>Evidence basis<select name="basis" aria-label="Evidence basis">
      {Object.entries(basis).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
    </select></label>
    {Object.entries(proposalFields).map(([key, label]) => <label key={key}>{label}
      {["title", "question", "outcome_measure"].includes(key) ? <input name={key} required maxLength={500} /> :
        <textarea name={key} required maxLength={1000} />}
    </label>)}
    <fieldset><legend>Reviewed source passages</legend>
      <label>Evidence paper<select value={paper} aria-label="Evidence paper" onChange={event => setPaper(event.target.value)}>
        <option value="">Choose a paper</option>
        {papers.map(row => <option key={row.id} value={row.id}>{row.label}</option>)}
      </select></label>
      <label>Reviewed passage<select value={choice} aria-label="Reviewed passage" onChange={event => setChoice(event.target.value)}>
        <option value="">Choose a reviewed passage</option>
        {options.map((row, i) => <option value={i} key={row.field + row.passage_id}>{row.field} · Page {row.page} · {row.excerpt}</option>)}
      </select></label>
      {error && <p role="alert">{error}</p>}
      <button type="button" className="outline" disabled={!choice || refs.length >= 6} onClick={() => {
        const selected = options[Number(choice)];
        if (selected && !refs.some(ref => ref.field === selected.field && ref.passage_id === selected.passage_id)) setRefs([...refs, selected]);
      }}>Attach reviewed passage</button>
      {refs.length > 0 && <ul>{refs.map((ref, i) => <li key={ref.field + ref.passage_id}>
        {ref.excerpt} <button type="button" className="outline" onClick={() => setRefs(refs.filter((_, n) => n !== i))}>Remove passage</button>
      </li>)}</ul>}
    </fieldset>
    <button disabled={busy || !refs.length}>Save research proposal</button>
  </form>;
}

function ProposalDetail({ project, item, busy, submit }: {
  project: string; item: Detail; busy: boolean; submit: (path: string, data: object) => void;
}) {
  return <div className="opportunity-detail">
    <h3>{item.proposal.title}</h3>
    <p aria-live="polite">{statuses[item.novelty_state]}</p>
    {item.current_review && <p>{item.current_review.outcome !== item.novelty_state && statuses[item.current_review.outcome] + " · "}
      {item.current_review.rationale}{item.current_review.reviewed_scope && " · " + item.current_review.reviewed_scope}</p>}
    {!item.evidence_current && <p role="status">Source evidence is superseded. Create a proposal using current evidence.</p>}
    <dl>{Object.entries(proposalFields).filter(([key]) => key !== "title").map(([key, label]) => <div key={key}>
      <dt>{label}</dt><dd>{item.proposal[key]}</dd>
    </div>)}</dl>
    {item.evidence.length > 0 && <ul>{item.evidence.map(row => <li key={row.id + row.field}>
      <a href={sourceLink(project, row, row.id)}>{row.paper_title || "Publication"} · page {row.page}</a><p>{row.excerpt}</p>
    </li>)}</ul>}
    <details><summary>Search and screen prior work</summary>
      <SearchForm key={item.searches.length} busy={busy} submit={submit} />
      {item.searches.map(log => <article key={log.id} className="prior-log">
        <h4>{log.search.database} · {log.search.executed_on}{log.kind === "manual" && " · Manual log"}</h4>
        {log.search.scope && <p className="muted">{log.search.scope.searchable_papers} searchable of{" "}
          {log.search.scope.selected_papers} selected papers · Up to 10 returned passages</p>}
        <p>{log.search.query} · {log.search.retrieved} retrieved · {log.screening?.screened || 0} screened</p>
        <p className="muted">{log.search.year_from || "Any year"}–{log.search.year_to || "Any year"}
          {" · "}{log.search.inclusion}{" · "}{log.search.coverage_limits}</p>
        {!log.usable && <p>Screened local evidence is superseded.</p>}
        {log.screening && <ul>{log.screening.items.map((row, index) => {
          const candidate = log.candidates.find(item => item.passage_id === row.passage_id);
          return <li key={index}>{row.relation} · {row.url ? <a href={row.url} target="_blank" rel="noreferrer">{row.title}</a> :
            candidate ? <a href={sourceLink(project, candidate, candidate.passage_id)}>{candidate.title || "Publication"} · page {candidate.page}</a> :
              "Local passage"} · {row.notes}</li>;
        })}</ul>}
        {log.kind === "local" && !log.screening && log.candidates.length > 0 && <ScreenForm project={project}
          log={log} busy={busy} submit={data => submit("/searches/" + log.id + "/screen", data)} />}
      </article>)}
    </details>
    <details><summary>Review proposal</summary>
      <ReviewForm key={item.snapshot + ":" + item.latest_revision} item={item} busy={busy}
        submit={data => submit("/reviews", data)} />
    </details>
    {item.history.length > 0 && <details><summary>Opportunity review history ({item.history.length})</summary>
      <ol>{item.history.map(review => <li key={review.revision}>
        {statuses[review.outcome]} · {review.rationale}{review.reviewed_scope && " · " + review.reviewed_scope}
        {review.superseded && " · Superseded"}
      </li>)}</ol>
    </details>}
  </div>;
}

function SearchForm({ busy, submit }: { busy: boolean; submit: (path: string, data: object) => void }) {
  const [kind, setKind] = useState("local");
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const scope = {
      query: text(form, "query"), inclusion: text(form, "inclusion"), coverage_limits: text(form, "coverage"),
      year_from: text(form, "from") ? Number(form.get("from")) : null,
      year_to: text(form, "to") ? Number(form.get("to")) : null,
    };
    if (kind === "local") submit("/searches/local", { ...scope, matching: text(form, "matching") });
    else {
      const url = text(form, "url");
      submit("/searches/manual", { ...scope, database: text(form, "database"), executed_on: text(form, "date"),
        retrieved: Number(form.get("retrieved")), screened: Number(form.get("screened")), related: Number(form.get("related")),
        work: url ? [{ title: text(form, "work"), url, relation: text(form, "relation"), notes: text(form, "notes") }] : [],
      });
    }
  }
  return <form className="opportunity-form" onSubmit={save}>
    <label>Search source<select aria-label="Prior-art search source" value={kind} onChange={event => setKind(event.target.value)}>
      <option value="local">Run local project search</option><option value="manual">Log an external search</option>
    </select></label>
    <label>Exact query<input name="query" maxLength={220} required /></label>
    <div className="research-filters">
      <label>From year<input name="from" type="number" min={1000} max={9999} /></label>
      <label>Through year<input name="to" type="number" min={1000} max={9999} /></label>
    </div>
    <label>Inclusion criteria for this search<textarea name="inclusion" maxLength={1000} required /></label>
    <label>Coverage limits<textarea name="coverage" maxLength={1000} required /></label>
    {kind === "local" ? <label>Match<select name="matching" aria-label="Prior-art match">
      <option value="lexical">All search terms</option><option value="exact">Exact phrase</option>
    </select></label> : <>
      <label>Database<input name="database" maxLength={500} required /></label>
      <label>Search date<input name="date" type="date" required /></label>
      <div className="research-filters">{["Retrieved", "Screened", "Related"].map(label => <label key={label}>{label}
        <input name={label.toLowerCase()} type="number" min={0} max={100000} required />
      </label>)}</div>
      <fieldset><legend>One screened prior work item</legend>
        <label>Work title<input name="work" maxLength={500} /></label>
        <label>Source URL<input name="url" type="url" maxLength={500} /></label>
        <label>Relationship<select name="relation" aria-label="Prior-work relationship">
          <option value="context">Context</option><option value="different">Different scope</option><option value="overlap">Overlap</option>
        </select></label>
        <label>Screening notes<textarea name="notes" maxLength={1000} /></label>
      </fieldset>
    </>}
    <button disabled={busy}>{kind === "local" ? "Search and record" : "Record external search"}</button>
  </form>;
}

function ScreenForm({ project, log, busy, submit }: { project: string; log: Log; busy: boolean; submit: (data: object) => void }) {
  return <form onSubmit={event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const items = log.candidates.flatMap(row => {
      const relation = text(form, "relation-" + row.passage_id);
      return relation ? [{ passage_id: row.passage_id, relation, notes: text(form, "note-" + row.passage_id) }] : [];
    });
    if (items.length) submit({ items });
  }}>
    {log.candidates.map((row, i) => <fieldset key={row.passage_id}><legend>Candidate {i + 1}</legend>
      <a href={sourceLink(project, row, row.passage_id)}>{row.title || "Publication"} · page {row.page}</a>
      <p>{row.excerpt}</p>
      <label>Disposition<select name={"relation-" + row.passage_id} aria-label={"Disposition " + (i + 1)}>
        <option value="">Skip</option><option value="context">Context</option><option value="different">Different scope</option>
        <option value="overlap">Overlap</option><option value="excluded">Exclude</option>
      </select></label>
      <label>Screening rationale<input name={"note-" + row.passage_id} maxLength={1000} /></label>
    </fieldset>)}
    <button disabled={busy}>Save screening decisions</button>
  </form>;
}

function ReviewForm({ item, busy, submit }: { item: Detail; busy: boolean; submit: (data: object) => void }) {
  const [outcome, setOutcome] = useState(item.current_review?.outcome || "insufficient_evidence");
  return <form className="opportunity-form" onSubmit={event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    submit({ snapshot: item.snapshot, expected_revision: item.latest_revision, outcome,
      rationale: text(form, "rationale"), reviewed_scope: text(form, "scope") || null,
      acknowledge_scope_limits: Boolean(form.get("acknowledge")),
      rubric: Object.fromEntries(["relevance", "feasibility", "evidence", "prior_art"].map(key => [key, Number(form.get(key))])),
    });
  }}>
    <label>Opportunity decision<select aria-label="Opportunity decision" value={outcome} onChange={event => setOutcome(event.target.value)}>
      {["insufficient_evidence", "needs_revision", "prior_art_overlap", "scoped_support"].map(value =>
        <option key={value} value={value} disabled={value === "scoped_support" && !item.evidence_current}>{statuses[value]}</option>)}
    </select></label>
    <div className="research-filters">{Object.entries({
      relevance: "Relevance", feasibility: "Feasibility", evidence: "Evidence coverage", prior_art: "Prior-art review",
    }).map(([key, label]) => <label key={key}>{label}<select name={key} aria-label={label}>
      <option value="0">0 · Insufficient</option><option value="1">1 · Adequate within scope</option>
      <option value="2">2 · Strong within scope</option>
    </select></label>)}</div>
    <label>Review rationale<textarea name="rationale" required maxLength={1000} /></label>
    <label>Reviewed scope<input name="scope" maxLength={500} required={outcome === "scoped_support"} /></label>
    {outcome === "scoped_support" && <label className="check"><input type="checkbox" name="acknowledge" required />
      I reviewed the search coverage and limit this decision to the stated scope.
    </label>}
    <button disabled={busy}>Save opportunity review</button>
  </form>;
}
