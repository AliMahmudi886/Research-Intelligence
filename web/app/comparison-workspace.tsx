"use client";

import { FormEvent, useState } from "react";

type Option = { id: string; label: string };
type Source = {
  kind?: "metadata" | "passage"; id: string; paper_id: string; document_id: string; run_id: string;
  page: number; excerpt: string; provider?: string; field?: string; observation_id?: string; checked_at?: string;
  provider_id?: string; reference_doi?: string;
};
type Paper = { id: string; title: string | null; doi: string | null; year: number | null; retracted: boolean };
type Cell = { state: string; value?: string; evidence: Source[]; attribution?: string };
type Status = "unknown" | "noncomparable" | "comparable" | "restricted";
type Review = {
  revision: number; status: Status; rationale: string; restriction?: string; superseded?: boolean;
  conditions: Record<string, { quote: string; left_passage: string; right_passage: string }>;
  disagreement?: { state: string; proposition: string; left_passage: string; right_passage: string;
    reasoning: string; confirms_incompatible_claims: boolean };
};
type Matrix = { papers: Paper[]; rows: { field: string; cells: Cell[] }[]; status: Status; precheck: Status;
  snapshot: string; latest_revision: number; current_review: Review | null; history: Review[]; reasons: string[];
};
type GraphNode = { id: string; kind: string; label: string; year?: number | null; retracted?: boolean };
type Graph = { nodes: GraphNode[]; edges: { id: string; type: string; source: string; target: string;
  status: string; provenance: Source[]; proposition?: string; reasoning?: string }[]; chronology: GraphNode[]; citation_distances: Record<string, number> | null;
  papers_truncated: boolean; paper_limit: number; omitted_edges: number;
};

const statuses: Record<Status, string> = {
  unknown: "Comparability unknown", noncomparable: "Noncomparable",
  comparable: "Comparable after review", restricted: "Comparable with restriction",
};
const dimensions = {
  task: "Task", population: "Population", dataset_version: "Dataset version", split: "Data split",
  metric_definition: "Metric definition", direction: "Metric direction", protocol: "Evaluation protocol",
};
const relations: Record<string, string> = {
  CITES: "cites", HAS_AUTHOR: "has author", HAS_AFFILIATION: "lists affiliation", STUDIES_TOPIC: "has topic",
  USES_METHOD: "uses method", USES_DATASET: "uses dataset", EVALUATES_WITH: "uses metric",
  REPORTS_RESULT: "reports result", CANDIDATE_DISAGREEMENT: "candidate disagreement", CONTRADICTS: "reviewed contradiction",
};
const messages: Record<string, string> = {
  metric_pair_unverified: "Both papers need matching, author-reported metric labels and units.",
  comparison_dimensions_required: "Provide source evidence for each comparison condition.",
  comparison_condition_unverified: "Each shared quote must occur exactly in both linked passages.",
  metric_direction_unverified: "Use the exact source wording “higher is better” or “lower is better”.",
  disagreement_evidence_required: "Select distinct reviewed passages from the two papers.",
  contradiction_requires_comparable_review: "Confirmation requires a comparable pair and an explicit incompatibility review.",
  comparison_revision_conflict: "The pair or its review changed. Load the comparison again.",
  comparison_paper_missing: "Both papers must belong to this project's active library.",
};

async function fetchResult<T>(url: string, data?: object): Promise<T> {
  const response = await fetch(url, {
    method: data ? "POST" : "GET", cache: "no-store",
    headers: data ? { "Content-Type": "application/json" } : undefined,
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) throw new Error(messages[result?.detail] || "The evidence request could not be completed.");
  return result as T;
}

function sourceHref(project: string, source: Source) {
  return "/?" + new URLSearchParams({
    project, paper: source.paper_id, document: source.document_id, run: source.run_id, passage: source.id,
  });
}

function SourceCards({ project, sources }: { project: string; sources: Source[] }) {
  return <ul className="comparison-sources">{sources.map((source, index) => <li key={(source.id || source.observation_id) + "-" + index}>
    {source.kind === "metadata" ? <>
      {source.provider} · {source.field} · {source.checked_at && new Date(source.checked_at).toLocaleDateString()}
      {source.reference_doi && <small>Deposited reference DOI {source.reference_doi}</small>}
      {source.provider === "crossref" && source.provider_id && <a
        href={"https://api.crossref.org/works/" + source.provider_id.split("/").map(encodeURIComponent).join("/")}
        target="_blank" rel="noreferrer">Open provider record ↗</a>}
      <small>Source observation {source.observation_id}</small>
    </> : <>
      <a href={sourceHref(project, source)}>Open source · page {source.page}</a>
      <small>{source.excerpt}</small>
    </>}
  </li>)}</ul>;
}

export default function ComparisonWorkspace({ project, papers }: { project: string; papers: Option[] }) {
  const [matrix, setMatrix] = useState<Matrix>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const endpoint = "/v1/projects/" + project + "/comparison";

  async function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const settings = new FormData(event.currentTarget);
    const left = String(settings.get("left")), right = String(settings.get("right"));
    if (!left || left === right) { setError("Choose two different papers."); return; }
    setBusy(true);
    setError("");
    setMatrix(undefined);
    try {
      setMatrix(await fetchResult<Matrix>(endpoint + "?" + new URLSearchParams({ left_id: left, right_id: right })));
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  async function save(data: object) {
    setBusy(true);
    setError("");
    try { setMatrix(await fetchResult<Matrix>(endpoint + "/reviews", data)); }
    catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <section className="panel comparison-panel" aria-label="Paper comparison">
      <h2>Compare reviewed papers</h2>
      {papers.length < 2 && <p className="muted">Save two papers to compare their reviewed fields.</p>}
      <form onSubmit={load}>
        <div className="research-filters">
          {["left", "right"].map((side, index) => <label key={side}>{index ? "Second paper" : "First paper"}
            <select aria-label={index ? "Second paper" : "First paper"} name={side} required>
              <option value="">Choose a paper</option>
              {papers.map(paper => <option value={paper.id} key={paper.id}>{paper.label}</option>)}
            </select>
          </label>)}
        </div>
        <button disabled={busy || papers.length < 2}>Load comparison</button>
      </form>
      {error && <p role="alert" className="message">{error}</p>}
      {matrix && <>
        <h3 aria-live="polite">{statuses[matrix.status]}</h3>
        {matrix.reasons.includes("units_differ") && <p>Reported units differ.</p>}
        {matrix.reasons.includes("metric_labels_differ") && <p>Reported metric labels differ.</p>}
        {matrix.reasons.includes("author_reported_metric_missing") && <p>Both papers need reviewed, author-reported metrics.</p>}
        {matrix.current_review?.restriction && <p>{matrix.current_review.restriction}</p>}
        <div className="matrix-scroll" tabIndex={0} aria-label="Comparison matrix">
          <table>
            <thead><tr><th scope="col">Field</th>{matrix.papers.map(paper => <th scope="col" key={paper.id}>
              {paper.title || paper.doi || "Untitled paper"}
              {paper.retracted && <small>Source notice or withdrawal</small>}
            </th>)}</tr></thead>
            <tbody>{matrix.rows.map(row => <tr key={row.field}>
              <th scope="row">{row.field.replaceAll("_", " ")}</th>
              {row.cells.map((cell, index) => <td key={index}>
                {cell.value || cell.state.replaceAll("_", " ")}
                {cell.attribution === "cited_work" && <small>Reported by other work</small>}
                {cell.evidence.length > 0 && <SourceCards project={project} sources={cell.evidence} />}
              </td>)}
            </tr>)}</tbody>
          </table>
        </div>
        <details>
          <summary>Review comparability or disagreement</summary>
          <PairForm key={matrix.snapshot + ":" + matrix.latest_revision} matrix={matrix} busy={busy} save={save} />
        </details>
        {matrix.history.length > 0 && <details>
          <summary>Comparison review history ({matrix.history.length})</summary>
          <ol>{matrix.history.map(review => <li key={review.revision}>
            {statuses[review.status]} · {review.rationale}{review.superseded && " · Superseded evidence"}
          </li>)}</ol>
        </details>}
      </>}
    </section>
    <GraphExplorer project={project} papers={papers} />
  </>;
}

function PairForm({ matrix, busy, save }: { matrix: Matrix; busy: boolean; save: (data: object) => void }) {
  const previous = matrix.current_review;
  const [status, setStatus] = useState<Status>(previous?.status || matrix.precheck);
  const [dispute, setDispute] = useState(previous?.disagreement?.state || "");
  const sources = matrix.papers.map((_, side) => [...new Map(
    matrix.rows.flatMap(row => row.cells[side].state === "accepted" ? row.cells[side].evidence : [])
      .map(source => [source.id, source] as const),
  ).values()]);
  const aligned = status === "comparable" || status === "restricted";

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (key: string) => String(form.get(key) || "");
    save({
      left_id: matrix.papers[0].id, right_id: matrix.papers[1].id, snapshot: matrix.snapshot,
      expected_revision: matrix.latest_revision, status, rationale: value("rationale"),
      restriction: status === "restricted" ? value("restriction") : null,
      conditions: aligned ? Object.fromEntries(Object.keys(dimensions).map(key => [key, {
        quote: value(key + "_quote"), left_passage: value(key + "_left"), right_passage: value(key + "_right"),
      }])) : {},
      disagreement: dispute ? {
        state: dispute, proposition: value("proposition"), reasoning: value("reasoning"),
        left_passage: value("dispute_left"), right_passage: value("dispute_right"),
        confirms_incompatible_claims: Boolean(form.get("confirms")),
      } : null,
    });
  }

  function anchor(name: string, side: number, current?: string) {
    return <label>{matrix.papers[side].title || (side ? "Second paper" : "First paper")} source
      <select aria-label={name.replaceAll("_", " ") + " source"} name={name} defaultValue={current || ""} required>
        <option value="">Choose a reviewed passage</option>
        {sources[side].map(item => <option key={item.id} value={item.id}>Page {item.page} · {item.excerpt}</option>)}
      </select>
    </label>;
  }

  return <form className="comparison-form" onSubmit={submit}>
    <label>Comparability<select aria-label="Comparability" value={status} onChange={event => setStatus(event.target.value as Status)}>
      <option value="unknown">Unknown</option><option value="noncomparable">Noncomparable</option>
      <option value="comparable" disabled={matrix.precheck === "noncomparable"}>Comparable</option>
      <option value="restricted" disabled={matrix.precheck === "noncomparable"}>Comparable with restriction</option>
    </select></label>
    {status === "restricted" && <label>Restriction<input name="restriction" maxLength={500} defaultValue={previous?.restriction} required /></label>}
    {aligned && Object.entries(dimensions).map(([field, label]) => <fieldset key={field}>
      <legend>{label}</legend>
      <label>Shared quote<input name={field + "_quote"} maxLength={500} defaultValue={previous?.conditions[field]?.quote} required /></label>
      {anchor(field + "_left", 0, previous?.conditions[field]?.left_passage)}
      {anchor(field + "_right", 1, previous?.conditions[field]?.right_passage)}
    </fieldset>)}
    <label>Review rationale<textarea name="rationale" maxLength={1000} defaultValue={previous?.rationale} required /></label>
    <label>Disagreement<select aria-label="Disagreement" value={dispute} onChange={event => setDispute(event.target.value)}>
      <option value="">No disagreement decision</option><option value="candidate">Candidate</option>
      <option value="confirmed" disabled={status !== "comparable"}>Confirm incompatible claims</option>
      <option value="rejected">Reject disagreement</option>
    </select></label>
    {dispute && <>
      <label>Shared proposition<input name="proposition" maxLength={500} defaultValue={previous?.disagreement?.proposition} required /></label>
      {anchor("dispute_left", 0, previous?.disagreement?.left_passage)}
      {anchor("dispute_right", 1, previous?.disagreement?.right_passage)}
      <label>Disagreement reasoning<textarea name="reasoning" maxLength={1000} defaultValue={previous?.disagreement?.reasoning} required /></label>
      {dispute === "confirmed" && <label className="check"><input name="confirms" type="checkbox" required />
        I verified these passages make incompatible claims about the same proposition.
      </label>}
    </>}
    <button disabled={busy}>Save comparison review</button>
  </form>;
}

function GraphExplorer({ project, papers }: { project: string; papers: Option[] }) {
  const [result, setResult] = useState<Graph>();
  const [view, setView] = useState("all");
  const [shown, setShown] = useState("all");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const query = new URLSearchParams({ view: view === "chronology" ? "all" : view, depth: String(data.get("depth") || "2") });
    const root = String(data.get("root") || "");
    if (root && view !== "chronology") query.set("root", root);
    setError("");
    setBusy(true);
    try {
      setResult(await fetchResult<Graph>("/v1/projects/" + project + "/evidence-graph?" + query));
      setShown(view);
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }
  const names = new Map(result?.nodes.map(node => [node.id, node.label]));
  return <section className="panel comparison-panel" aria-label="Evidence graph">
    <h2>Explore evidence relationships</h2>
    <form onSubmit={load}>
      <div className="research-filters">
        <label>Graph view<select aria-label="Graph view" value={view} onChange={event => setView(event.target.value)}>
          <option value="all">All relationships</option><option value="citations">Citation paths</option>
          <option value="people">Authors and affiliations</option><option value="topics">Topics</option>
          <option value="methods">Methods, datasets and results</option><option value="disputes">Disagreements</option>
          <option value="chronology">Publication chronology</option>
        </select></label>
        <label>Start paper<select name="root" aria-label="Start paper" disabled={view === "chronology"}>
          <option value="">Entire project</option>
          {papers.map(paper => <option value={paper.id} key={paper.id}>{paper.label}</option>)}
        </select></label>
        <label>Citation depth<select name="depth" aria-label="Citation depth" defaultValue="2"
          disabled={view !== "all" && view !== "citations"}>
          <option value="0">0 hops</option><option value="1">1 hop</option><option value="2">2 hops</option>
        </select></label>
      </div>
      <button disabled={busy}>Load evidence graph</button>
    </form>
    {error && <p role="alert" className="message">{error}</p>}
    {result && <>
      <p className="muted">{result.chronology.length} papers · {result.edges.length} relationships
        {result.papers_truncated && " · Limited to " + result.paper_limit + " papers"}
        {result.omitted_edges > 0 && " · " + result.omitted_edges + " relationships omitted"}</p>
      {shown === "chronology" ? <ol>{result.chronology.map(row => <li key={row.id}>
        {row.year || "Year unavailable"} · {row.label}{row.retracted && " · Source notice or withdrawal"}
      </li>)}</ol> : result.edges.length ? <ul className="graph-edges">{result.edges.map(edge => <li key={edge.id}>
        <span>{names.get(edge.source)}</span><strong>{relations[edge.type] || edge.type} →</strong><span>{names.get(edge.target)}</span>
        {edge.type === "CITES" && result.citation_distances?.[edge.target] !== undefined &&
          <small>{result.citation_distances[edge.target]} hops</small>}
        <details><summary>Relationship evidence</summary>
          {edge.proposition && <p>{edge.proposition} · {edge.reasoning}</p>}
          <SourceCards project={project} sources={edge.provenance} />
        </details>
      </li>)}</ul> : <p>No relationships are available in this view.</p>}
    </>}
  </section>;
}
