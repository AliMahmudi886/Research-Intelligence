"use client";

import { FormEvent, useRef, useState } from "react";
import type { Anchor } from "./document-reader";

type Mode = "search" | "answer";
type Hit = {
  title: string | null; year: number | null; doi: string | null; source_url: string | null;
  paper_id: string; document_id: string; parse_run_id: string; passage_id: string;
  page: number; excerpt: string; page_quality: string;
};
type Scope = {
  reading_list_name: string | null; year_from: number | null; year_to: number | null;
  selected_papers: number; searchable_papers: number; partially_parsed_papers: number; metadata_only_papers: number;
  unavailable_papers: number; source_notice_excluded: number; unknown_year_excluded: number;
};
type ResearchRun = {
  trace: { id: string; created_at: string; duration_ms: number; scope: Scope };
  parts: { reason: string | null; invalid_anchors_skipped: number; hits: Hit[] }[];
};

const defaults = { matching: "lexical", list: "", from: "", to: "" };
const examples: Record<Mode, string> = {
  search: "Mosaic synthetic evaluation corpus",
  answer: "Which Mosaic synthetic evaluation corpus?\nUnrecorded satellite readings",
};
const reasons: Record<string, string> = {
  unsupported_question: "Try a short factual question such as which dataset was used. This search cannot establish a cause or rank studies.",
  no_searchable_documents: "This selection has no searchable PDFs. Try the entire project or attach a text-based PDF to a saved paper.",
  no_indexable_terms: "Try a specific keyword or choose Exact phrase in the filters.",
  no_verified_passages: "Candidate passages could not be verified against their stored PDF text.",
  no_matches: "No passages matched. Try a shorter phrase or broaden your filters.",
};

function passageAnchor(project: string, hit: Hit): Anchor {
  return { project, paper: hit.paper_id, document: hit.document_id, run: hit.parse_run_id, passage: hit.passage_id };
}

function publicationLink(hit: Hit) {
  return hit.doi ? "https://doi.org/" + hit.doi.split("/").map(encodeURIComponent).join("/") : hit.source_url;
}

export default function ProjectResearch({ project, lists, demo, paperCount, onOpenLibrary, onOpenCitation }: {
  project: string; lists: { id: string; name: string }[]; demo: boolean; paperCount?: number;
  onOpenLibrary: () => void; onOpenCitation: (citation: Anchor) => void;
}) {
  const field = useRef<HTMLInputElement | HTMLTextAreaElement>(null);
  const [mode, setMode] = useState<Mode>("search");
  const [drafts, setDrafts] = useState<Record<Mode, string>>({ search: "", answer: "" });
  const [filters, setFilters] = useState(defaults);
  const [result, setResult] = useState<{ run: ResearchRun; terms: string[] }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function changeQuery(value: string) {
    setDrafts(previous => ({ ...previous, [mode]: value }));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void runSearch(drafts[mode], filters);
  }

  function tryExample() {
    changeQuery(examples[mode]);
    setFilters(defaults);
    void runSearch(examples[mode], defaults);
  }

  async function runSearch(input: string, scope: typeof defaults) {
    const terms = mode === "answer" ? input.split(/\r?\n/).map(line => line.trim()).filter(Boolean) : [input.trim()];
    if (!terms.length || terms.length > 4 || terms.some(term => !term || term.length > 220)) {
      setError(mode === "search" ? "Enter a search term of up to 220 characters." :
        "Enter one to four questions, each on a separate line and up to 220 characters.");
      return;
    }
    const { from, to } = scope;
    if ([from, to].some(year => year && (!/^\d{4}$/.test(year) || Number(year) < 1000))) {
      setError("Enter publication years between 1000 and 9999.");
      return;
    }
    if (from && to && Number(from) > Number(to)) {
      setError("The start year must be at or before the end year.");
      return;
    }
    setBusy(true);
    setError("");
    setResult(undefined);
    try {
      const response = await fetch("/v1/projects/" + project + "/research-search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({
          mode, terms, matching: scope.matching, reading_list_id: scope.list || null,
          year_from: from ? Number(from) : null, year_to: to ? Number(to) : null,
        }),
      });
      if (response.status === 503) throw new Error("Search timed out. Narrow the reading list or publication years and try again.");
      if (!response.ok) throw new Error("Search could not be completed. Check your filters and try again.");
      setResult({ run: await response.json() as ResearchRun, terms });
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Research search failed.");
    } finally { setBusy(false); }
  }

  const filterCount = Number(filters.matching !== defaults.matching) + Number(!!filters.list) + Number(!!(filters.from || filters.to));
  const parts = result?.run.parts ?? [];
  const hitCount = parts.reduce((total, part) => total + part.hits.length, 0);
  const answered = parts.filter(part => part.hits.length > 0).length;

  return <section className="panel project-research" aria-label="Project research search">
    <h2>Find evidence in your PDFs</h2>
    {paperCount === 0 && <div className="search-empty">
      <h3>Add your first paper</h3>
      <p>Save a paper in the library and attach its PDF to search the text.</p>
      <button type="button" onClick={onOpenLibrary}>Go to paper library</button>
    </div>}
    <div hidden={paperCount === 0}>
      <div className="search-modes" role="group" aria-label="Research mode">
        {(["search", "answer"] as const).map(item => <button key={item} type="button" aria-pressed={mode === item}
          disabled={busy} onClick={() => {
            if (item === mode) return;
            setMode(item);
            setResult(undefined);
            setError("");
          }}>{item === "search" ? "Search by keyword" : "Ask a question"}</button>)}
      </div>
      <form onSubmit={submit}>
        <div className="query-field">
          {mode === "search" ? <label>Search terms<input ref={node => { field.current = node; }}
            maxLength={220} required value={drafts.search} onChange={event => changeQuery(event.target.value)}
            placeholder="Enter a term or phrase from your papers" /></label> :
            <label>Research questions<textarea ref={node => { field.current = node; }}
              aria-describedby="question-help" maxLength={883} required value={drafts.answer}
              onChange={event => changeQuery(event.target.value)} placeholder="Which dataset was used?" />
              <span id="question-help" className="muted">Enter up to four short factual questions, one per line. Results quote your PDFs.</span>
            </label>}
        </div>
        <details className="search-options">
          <summary>Search filters{filterCount > 0 && <span className="filter-count">{filterCount} active</span>}</summary>
          <div className="research-filters">
            <label>Match<select value={filters.matching} onChange={event => setFilters({ ...filters, matching: event.target.value })}>
              <option value="lexical">All search terms</option><option value="exact">Exact phrase</option>
            </select></label>
            <label>Reading list<select aria-label="Research reading list" value={filters.list}
              onChange={event => setFilters({ ...filters, list: event.target.value })}>
              <option value="">Entire project</option>
              {lists.map(list => <option key={list.id} value={list.id}>{list.name}</option>)}
            </select></label>
            <label>From year<input type="number" min={1000} max={9999} value={filters.from}
              onChange={event => setFilters({ ...filters, from: event.target.value })} /></label>
            <label>Through year<input type="number" min={1000} max={9999} value={filters.to}
              onChange={event => setFilters({ ...filters, to: event.target.value })} /></label>
          </div>
          {filterCount > 0 && <button className="outline reset-filters" type="button" disabled={busy}
            onClick={() => setFilters(defaults)}>Reset filters</button>}
        </details>
        <div className="search-actions">
          <button disabled={busy}>{mode === "search" ? "Search evidence" : "Find evidence for questions"}</button>
          {demo && <button className="outline" type="button" onClick={tryExample} disabled={busy}>
            {mode === "search" ? "Try sample search" : "Try sample questions"}
          </button>}
        </div>
      </form>
      {busy && <p role="status">Searching selected sources…</p>}
      {error && <p role="alert" className="message">{error}</p>}
      {result && <div className="research-results">
        <h3 role="status">{mode === "answer" ? "Evidence found for " + answered + " of " + parts.length + " questions" :
          hitCount + " matching " + (hitCount === 1 ? "passage" : "passages")}</h3>
        <ScopeDetails scope={result.run.trace.scope} />
        {parts.map((part, index) => <section key={index} aria-label={"Result for " + result.terms[index]}>
          <h4>{result.terms[index]}</h4>
          {!part.hits.length && <p className="search-empty">{reasons[part.reason || ""] || "Insufficient evidence in this scope."}</p>}
          {part.invalid_anchors_skipped > 0 && <p className="muted">Unverified passages were skipped.</p>}
          {part.hits.length > 0 && <ol className="research-hits">{part.hits.map(hit => {
            const citation = passageAnchor(project, hit);
            const publication = publicationLink(hit);
            return <li key={hit.passage_id}>
              <div className="research-source">
                <strong>{hit.title || "Untitled publication"}</strong>{hit.year && <span className="hit-year">{hit.year}</span>}
                {hit.page_quality !== "text" && <span className="muted">Check PDF text quality</span>}
              </div>
              <blockquote>{hit.excerpt}</blockquote>
              <div className="actions">
                <a className="passage-link" href={"/?" + new URLSearchParams(citation)} onClick={event => {
                  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
                  event.preventDefault();
                  onOpenCitation(citation);
                }}>{hit.page_quality === "text" ? "View highlight on page " : "Open PDF · page "}{hit.page} <span aria-hidden="true">↗</span></a>
                {publication && <a href={publication} target="_blank" rel="noreferrer">Publication ↗</a>}
              </div>
            </li>;
          })}</ol>}
        </section>)}
        {!hitCount && <div className="search-actions">
          <button type="button" className="outline" onClick={() => field.current?.focus()}>Edit search</button>
          {!result.run.trace.scope.searchable_papers && <button type="button" className="outline" onClick={onOpenLibrary}>
            Open paper library
          </button>}
        </div>}
        <details>
          <summary>Search details</summary>
          <p className="muted">{new Date(result.run.trace.created_at).toLocaleString()} · {result.run.trace.duration_ms} ms · {result.run.trace.id}</p>
        </details>
      </div>}
    </div>
  </section>;
}

function ScopeDetails({ scope }: { scope: Scope }) {
  const gaps: [number, string][] = [
    [scope.partially_parsed_papers, "with incomplete PDF text"],
    [scope.metadata_only_papers, "without a PDF"],
    [scope.unavailable_papers, "with PDFs not ready to search"],
    [scope.source_notice_excluded, "withheld for a source update"],
    [scope.unknown_year_excluded, "missing a publication year"],
  ];
  return <div className="research-scope">
    <p>{scope.reading_list_name || "Entire project"} · {scope.searchable_papers} of {scope.selected_papers} selected papers searched
      {scope.year_from || scope.year_to ? " · Years " + (scope.year_from || "any") + "–" + (scope.year_to || "any") : ""}</p>
    {gaps.some(([count]) => count > 0) && <details>
      <summary>Why some papers are missing or incomplete</summary>
      <ul className="muted">{gaps.filter(([count]) => count > 0).map(([count, label]) => <li key={label}>{count} {label}</li>)}</ul>
    </details>}
  </div>;
}
