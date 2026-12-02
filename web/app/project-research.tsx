"use client";

import { FormEvent, useState } from "react";

type Mode = "search" | "answer";
type Hit = {
  title: string | null; year: number | null; doi: string | null; source_url: string | null;
  paper_id: string; document_id: string; parse_run_id: string; passage_id: string;
  page: number; excerpt: string; page_quality: string;
};
type Outcome = "matching_passages" | "partial_evidence" | "insufficient_evidence";
type Scope = {
  reading_list_name: string | null; year_from: number | null; year_to: number | null; matching: "lexical" | "exact";
  selected_papers: number; searchable_papers: number; partially_parsed_papers: number; metadata_only_papers: number;
  unavailable_papers: number; source_notice_excluded: number; unknown_year_excluded: number;
};
type ResearchRun = {
  trace: { id: string; outcome: Outcome; created_at: string; duration_ms: number; scope: Scope };
  parts: { status: Outcome; reason: string | null; invalid_anchors_skipped: number; hits: Hit[] }[];
};

const outcomes: Record<Outcome, string> = {
  matching_passages: "Matching source passages",
  partial_evidence: "Partial evidence",
  insufficient_evidence: "Insufficient evidence",
};

const reasons: Record<string, string> = {
  unsupported_question: "This mode retrieves excerpts for short factual questions. Causal explanations and rankings need additional evidence review.",
  no_searchable_documents: "This scope has no searchable PDF text.",
  no_indexable_terms: "The query contains no indexable terms. Try a specific keyword or an exact phrase.",
  no_verified_passages: "Candidate passages could not be verified against their stored PDF text.",
  no_matches: "No passages matched the terms in the selected scope.",
};

function passageLink(project: string, hit: Hit) {
  return "/?" + new URLSearchParams({
    project, paper: hit.paper_id, document: hit.document_id, run: hit.parse_run_id, passage: hit.passage_id,
  });
}

function publicationLink(hit: Hit) {
  if (hit.doi) return "https://doi.org/" + hit.doi.split("/").map(encodeURIComponent).join("/");
  return hit.source_url;
}

export default function ProjectResearch({ project, lists }: { project: string; lists: { id: string; name: string }[] }) {
  const [mode, setMode] = useState<Mode>("search");
  const [run, setRun] = useState<ResearchRun>();
  const [submitted, setSubmitted] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const query = String(fields.get("query") || "").trim();
    const terms = mode === "answer" ? query.split(/\r?\n/).map(line => line.trim()).filter(Boolean) : [query];
    if (!terms.length || terms.length > 4 || terms.some(term => !term || term.length > 220)) {
      setError("Enter up to four lines of 1–220 characters each.");
      return;
    }
    const from = fields.get("year_from");
    const to = fields.get("year_to");
    if (from && to && Number(from) > Number(to)) {
      setError("The start year must be at or before the end year.");
      return;
    }
    setBusy(true);
    setError("");
    setRun(undefined);
    try {
      const response = await fetch("/v1/projects/" + project + "/research-search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({
          mode, terms, matching: fields.get("matching"), reading_list_id: fields.get("reading_list_id") || null,
          year_from: from ? Number(from) : null, year_to: to ? Number(to) : null,
        }),
      });
      if (response.status === 503) throw new Error("Search timed out. Narrow the reading list or publication years and try again.");
      if (!response.ok) throw new Error("Research search could not be completed. Check the filters and try again.");
      setRun(await response.json() as ResearchRun);
      setSubmitted(terms);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Research search failed.");
    } finally { setBusy(false); }
  }

  return <section className="panel project-research" aria-label="Project research search">
    <h2>Search project evidence</h2>
    <form onSubmit={submit}>
      <div className="research-filters">
        <label>Research mode<select aria-label="Research mode" value={mode} disabled={busy} onChange={event => {
          setMode(event.target.value as Mode);
          setRun(undefined);
          setError("");
        }}>
          <option value="search">Search passages</option><option value="answer">Ask from sources</option>
        </select></label>
        <label>Match<select aria-label="Match" name="matching">
          <option value="lexical">All search terms</option><option value="exact">Exact phrase</option>
        </select></label>
        <label>Reading list<select aria-label="Research reading list" name="reading_list_id">
          <option value="">Entire project</option>
          {lists.map(list => <option key={list.id} value={list.id}>{list.name}</option>)}
        </select></label>
      </div>
      {mode === "search" ? <label>Search terms<input name="query" maxLength={220} required /></label> :
        <label>Research questions<textarea name="query" aria-describedby="question-help" maxLength={883} required />
          <span id="question-help" className="muted">Use one short question per line, up to four.</span>
        </label>}
      <details>
        <summary>Publication years</summary>
        <div className="research-filters">
          <label>From year<input name="year_from" type="number" min={1000} max={9999} /></label>
          <label>Through year<input name="year_to" type="number" min={1000} max={9999} /></label>
        </div>
      </details>
      <button disabled={busy}>{mode === "search" ? "Search evidence" : "Find evidence for questions"}</button>
    </form>
    {busy && <p role="status">Searching selected sources…</p>}
    {error && <p role="alert" className="message">{error}</p>}
    {run && <div className="research-results">
      <h3 aria-live="polite">{outcomes[run.trace.outcome]}</h3>
      <ScopeDetails scope={run.trace.scope} checkedAt={run.trace.created_at} />
      {run.parts.map((part, index) => <section key={index} aria-label={"Result for " + submitted[index]}>
        <h4>{submitted[index]}</h4>
        {!part.hits.length && <p>{reasons[part.reason || ""] || "Insufficient evidence in this scope."}</p>}
        {part.invalid_anchors_skipped > 0 && <p className="muted">Unverified passages were skipped.</p>}
        {part.hits.length > 0 && <ol className="research-hits">{part.hits.map(hit => <li key={hit.passage_id}>
          <div className="research-source">
            <strong>{hit.title || "Untitled publication"}</strong>{hit.year && " · " + hit.year}
            {hit.page_quality !== "text" && <span className="muted"> · Check parse quality</span>}
          </div>
          <blockquote>{hit.excerpt}</blockquote>
          <div className="actions">
            <a href={passageLink(project, hit)}>Open passage · page {hit.page}</a>
            {publicationLink(hit) && <a href={publicationLink(hit)!} target="_blank" rel="noreferrer">Publication ↗</a>}
          </div>
        </li>)}</ol>}
      </section>)}
      <details>
        <summary>Run trace</summary>
        <p className="muted">{run.trace.id} · {run.trace.duration_ms} ms</p>
      </details>
    </div>}
  </section>;
}

function ScopeDetails({ scope, checkedAt }: { scope: Scope; checkedAt: string }) {
  return <div className="research-scope">
    <p>{scope.reading_list_name || "Entire project"} · {scope.searchable_papers} searchable of {scope.selected_papers} selected papers
      {scope.year_from || scope.year_to ? " · Years " + (scope.year_from || "any") + "–" + (scope.year_to || "any") : ""}</p>
    <p className="muted">Current PDF runs · {new Date(checkedAt).toLocaleString()}
      {scope.partially_parsed_papers > 0 && " · " + scope.partially_parsed_papers + " partially parsed"}
      {scope.metadata_only_papers > 0 && " · " + scope.metadata_only_papers + " metadata only"}
      {scope.unavailable_papers > 0 && " · " + scope.unavailable_papers + " unready"}
      {scope.source_notice_excluded > 0 && " · " + scope.source_notice_excluded + " withheld for source notices"}
      {scope.unknown_year_excluded > 0 && " · " + scope.unknown_year_excluded + " excluded for unknown year"}</p>
  </div>;
}
