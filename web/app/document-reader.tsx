"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import EvidenceReview from "./evidence-review";

type Run = { id: string; state: State; error: string | null; parser: string; created_at: string };
type State = "queued" | "processing" | "ready" | "partial" | "failed";
type Doc = { id: string; filename: string; sha256: string; rights_basis: string; byte_count: number; runs: Run[] };
type Passage = { id: string; page_number: number; excerpt: string; boxes: [number, number, number, number][] };
type PageSummary = { number: number; width: number; height: number; quality: string };
type Page = PageSummary & { text: string; passages: Passage[] };
type Annotation = { id: string; body: string };
type Evidence = Passage & { annotations: Annotation[] };
type PassageSearch = { matches: Pick<Passage, "id" | "page_number" | "excerpt">[]; truncated: boolean };
export type Anchor = { project: string; paper: string; document: string; run: string; passage: string };

export function readAnchor(): Anchor | undefined {
  const values = new URLSearchParams(window.location.search);
  const project = values.get("project");
  const paper = values.get("paper");
  const document = values.get("document");
  const run = values.get("run");
  const passage = values.get("passage");
  const id = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
  if (project && paper && document && run && passage &&
      [project, paper, document, run, passage].every(value => id.test(value))) {
    return { project, paper, document, run, passage };
  }
}

const labels: Record<State, string> = {
  queued: "Queued", processing: "Processing", ready: "Ready", partial: "Partially parsed", failed: "Failed",
};

const errors: Record<string, string> = {
  pdf_required: "Choose a PDF file.",
  invalid_pdf_signature: "The file does not have a valid PDF signature.",
  incomplete_pdf: "The upload was interrupted. Try again.",
  pdf_size_limit: "The PDF exceeds 25 MiB.",
  project_storage_limit: "The project has reached its document storage limit.",
  rights_attestation_required: "Confirm that you have permission to process and store this PDF.",
  reprocess_limit: "This document has reached the five-run limit.",
  invalid_pdf: "The PDF could not be opened or read.",
  encrypted_pdf: "Encrypted PDFs are unsupported.",
  page_limit: "The PDF exceeds 150 pages.",
  unsupported_pdf_features: "The PDF includes attachments or scripts that this reader cannot process.",
  parser_timeout: "The parser could not finish within its time limit.",
  parser_failed: "The parser encountered an error. You can retry processing.",
  source_missing: "The stored PDF is missing or damaged.",
  search_phrase_required: "Enter a word or phrase to find in this PDF.",
};

async function fetchResult<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { ...init, cache: "no-store" });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const code = typeof result?.detail === "string" ? result.detail : "";
    throw new Error(errors[code] || "This document request could not be completed.");
  }
  return result as T;
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The request failed.";
}

function readable(run?: Run) {
  return run?.state === "ready" || run?.state === "partial";
}

export default function DocumentReader({ project, paper, anchor, sourceRevision, publicationUrl, onSearch, onOpenNotes }: {
  project: string; paper: string; anchor?: Anchor; sourceRevision: string; publicationUrl?: string;
  onSearch: () => void; onOpenNotes: () => void;
}) {
  const [documents, setDocuments] = useState<Doc[] | null>(null);
  const [documentId, setDocumentId] = useState(anchor?.document || "");
  const [runId, setRunId] = useState(anchor?.run || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const refreshVersion = useRef(0);
  const endpoint = "/v1/projects/" + project + "/papers/" + paper + "/documents";
  const active = documents?.some(doc => doc.runs.some(run => run.state === "queued" || run.state === "processing"));

  useEffect(() => {
    let cancelled = false;
    fetchResult<Doc[]>(endpoint).then(rows => {
      if (!cancelled) setDocuments(rows);
    }).catch(error => { if (!cancelled) setError(errorMessage(error)); });
    return () => { cancelled = true; };
  }, [endpoint]);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    let inFlight = false;
    const timer = window.setInterval(async () => {
      if (inFlight) return;
      inFlight = true;
      const version = refreshVersion.current;
      try {
        const rows = await fetchResult<Doc[]>(endpoint);
        if (!cancelled && version === refreshVersion.current) setDocuments(rows);
      } catch (error) {
        if (!cancelled) setError(errorMessage(error));
      } finally { inFlight = false; }
    }, 1800);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [endpoint, active]);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const file = data.get("pdf");
    if (!(file instanceof File) || !file.size) return;
    if (file.size > 25 * 1024 * 1024) { setError(errors.pdf_size_limit); return; }
    setBusy(true);
    setError("");
    try {
      const row = await fetchResult<Doc>(endpoint + "?" + new URLSearchParams({ name: file.name.slice(0, 200) }), {
        method: "POST", body: file, headers: {
          "Content-Type": "application/pdf",
          "X-Research-Processing": data.get("right") ? "authorized" : "",
        },
      });
      refreshVersion.current += 1;
      setDocuments(current => [row, ...(current || []).filter(doc => doc.id !== row.id)]);
      setDocumentId(row.id);
      setRunId(row.runs[0]?.id || "");
      form.reset();
    } catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  const document = documents?.find(doc => doc.id === documentId) || documents?.[0];
  const run = document?.runs.find(candidate => candidate.id === runId) || document?.runs[0];

  async function reprocess(document: Doc) {
    setBusy(true);
    setError("");
    try {
      const row = await fetchResult<Run>(endpoint + "/" + document.id + "/runs", { method: "POST" });
      refreshVersion.current += 1;
      setDocuments(current => (current || []).map(doc => doc.id === document.id ?
        { ...doc, runs: [row, ...doc.runs.filter(run => run.id !== row.id)] } : doc));
      setRunId(row.id);
    } catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  return <section className="document-reader" aria-label="PDF reader">
    {documents === null && !error && <p role="status">Loading PDF…</p>}
    {documents?.length === 0 && <div className="reader-empty">
      <p>This paper is saved in your library. Add an authorized PDF to open its pages and search its text.</p>
      {publicationUrl && <a href={publicationUrl} target="_blank" rel="noreferrer">Open publication ↗</a>}
    </div>}
    {error && <p role="alert" className="message">{error}</p>}
    <details className="reader-management" open={documents?.length === 0 || undefined}>
      <summary>{document ? "Manage PDFs and processing" : "Upload a PDF"}</summary>
      <form onSubmit={upload}>
        <label>Authorized PDF<input name="pdf" type="file" accept="application/pdf,.pdf" required /></label>
        <p className="muted upload-help">Maximum 25 MiB. A PDF with selectable text works best for search.</p>
      <label className="check"><input name="right" type="checkbox" required />
        I have permission to store and process this PDF in this workspace.
      </label>
        <button disabled={busy}>Upload PDF</button>
      </form>
      {document && run && <div className="reader-controls">
      <label>Document revision<select aria-label="Document revision" value={document.id} onChange={event => {
        setDocumentId(event.target.value); setRunId("");
      }}>
        {documents?.map(doc => <option key={doc.id} value={doc.id}>{doc.filename} · {doc.sha256.slice(0, 8)}</option>)}
      </select></label>
        <label>Processing run<select aria-label="Processing run" value={run.id}
          onChange={event => setRunId(event.target.value)}>
          {document.runs.map((r, index) => <option key={r.id} value={r.id}>
            {document.runs.length - index} · {labels[r.state]}
          </option>)}
        </select></label>
        <button className="outline" type="button" disabled={busy || run.state === "queued" || run.state === "processing"}
          onClick={() => reprocess(document)}>Reprocess PDF</button>
      </div>}
    </details>
    {run && !readable(run) && <p role="status" className="reader-empty">
      {run.state === "queued" || run.state === "processing" ?
        "PDF received. The reader opens automatically when processing finishes." :
        "PDF processing failed. " + (run.error ? (errors[run.error] || "Try another PDF or reprocess this file.") : "Try another PDF or reprocess this file.")}
    </p>}
    {run?.state === "ready" && !anchor && <div className="actions reader-next-step">
      <span>PDF ready</span><button className="outline" type="button" onClick={onSearch}>Search project PDFs</button>
    </div>}
    {document && run && readable(run) && <RunReader key={run.id} endpoint={endpoint + "/" + document.id + "/runs/" + run.id}
      anchor={anchor?.document === document.id && anchor.run === run.id ? anchor.passage : undefined}
      base={{ project, paper, document: document.id, run: run.id }} sourceRevision={sourceRevision} onOpenNotes={onOpenNotes} />}
  </section>;
}

function RunReader({ endpoint, anchor, base, sourceRevision, onOpenNotes }: {
  endpoint: string; anchor?: string; base: Omit<Anchor, "passage">; sourceRevision: string; onOpenNotes: () => void;
}) {
  const [summaries, setSummaries] = useState<PageSummary[]>([]);
  const [number, setNumber] = useState(1);
  const [page, setPage] = useState<Page>();
  const [evidence, setEvidence] = useState<Evidence>();
  const [error, setError] = useState("");
  const [pdfQuery, setPdfQuery] = useState("");
  const [pdfSearch, setPdfSearch] = useState<PassageSearch & { query: string }>();
  const [searchBusy, setSearchBusy] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [passageFilter, setPassageFilter] = useState("");
  const [annotationBusy, setAnnotationBusy] = useState(false);
  const [savedNotePassage, setSavedNotePassage] = useState("");
  const passageRequest = useRef(0);
  const jumpToPassage = useRef<string>(null);
  const mark = useRef<HTMLSpanElement>(null);
  const preview = useRef<HTMLDivElement>(null);
  const [copyResult, setCopyResult] = useState<{ id: string; message: string }>();

  useEffect(() => {
    let cancelled = false;
    const requestId = passageRequest.current;
    const source = anchor ? fetchResult<Evidence>(endpoint + "/passages/" + anchor) : Promise.resolve(undefined);
    Promise.all([fetchResult<PageSummary[]>(endpoint + "/pages"), source]).then(([pages, selected]) => {
      if (cancelled) return;
      setSummaries(pages);
      if (selected && requestId === passageRequest.current) {
        setNumber(selected.page_number);
        jumpToPassage.current = selected.id;
        setEvidence(selected);
      }
    }).catch(error => { if (!cancelled) setError(errorMessage(error)); });
    return () => { cancelled = true; };
  }, [endpoint, anchor]);

  useEffect(() => {
    let cancelled = false;
    fetchResult<Page>(endpoint + "/pages/" + number).then(detail => {
      if (!cancelled) setPage(detail);
    }).catch(error => { if (!cancelled) setError(errorMessage(error)); });
    return () => { cancelled = true; };
  }, [endpoint, number]);

  async function findInPdf(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const query = pdfQuery.trim();
    if (!query || searchBusy) return;
    setSearchBusy(true);
    setSearchError("");
    setPdfSearch(undefined);
    try {
      const result = await fetchResult<PassageSearch>(endpoint + "/passage-search?" + new URLSearchParams({ q: query }));
      setPdfSearch({ ...result, query });
    } catch (error) { setSearchError(errorMessage(error)); }
    finally { setSearchBusy(false); }
  }

  async function selectPassage(id: string, jump = false) {
    const requestId = ++passageRequest.current;
    jumpToPassage.current = null;
    try {
      const item = await fetchResult<Evidence>(endpoint + "/passages/" + id);
      if (requestId !== passageRequest.current) return;
      setNumber(item.page_number);
      if (jump) jumpToPassage.current = item.id;
      setEvidence(item);
    } catch (error) { if (requestId === passageRequest.current) setError(errorMessage(error)); }
  }

  async function annotate(event: FormEvent<HTMLFormElement>, passage: Evidence) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = new FormData(form).get("note");
    setAnnotationBusy(true);
    setError("");
    try {
      const note = await fetchResult<Annotation>(endpoint + "/passages/" + passage.id + "/annotations", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ body }),
      });
      setEvidence(item => item?.id === passage.id ? { ...item, annotations: [...item.annotations, note] } : item);
      setSavedNotePassage(passage.id);
      form.reset();
    } catch (error) { setError(errorMessage(error)); }
    finally { setAnnotationBusy(false); }
  }

  function changePage(next: number) {
    ++passageRequest.current;
    jumpToPassage.current = null;
    setEvidence(undefined);
    setNumber(next);
  }

  async function copyPassage(id: string) {
    const url = new URL("/?" + new URLSearchParams({ ...base, passage: id }), window.location.origin);
    try {
      await navigator.clipboard.writeText(url.href);
      setCopyResult({ id, message: "Link copied." });
    } catch {
      setCopyResult({ id, message: "Clipboard unavailable. Use the permanent link below." });
    }
  }

  const pageIndex = summaries.findIndex(item => item.number === number);
  const current = page?.number === number ? page : undefined;
  const selected = evidence?.page_number === number ? evidence : undefined;
  useEffect(() => {
    if (!current || !selected || jumpToPassage.current !== selected.id) return;
    jumpToPassage.current = null;
    (mark.current || preview.current)?.scrollIntoView({ block: "center" });
  }, [current, selected]);
  const filter = passageFilter.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matchingPassages = current?.passages.filter(passage => {
    const text = passage.excerpt.toLowerCase();
    return filter.every(term => text.includes(term));
  }) ?? [];
  const warnings: Record<string, string> = {
    no_text_layer: "This page has no embedded text. OCR is unavailable.",
    text_limited: "The embedded text is incomplete. Check the original page before citing.",
    no_geometry: "Some passages have no reliable region. Verify them visually.",
  };

  return <div className="run-reader">
    {error && <p role="alert" className="message">{error}</p>}
    <section className="panel pdf-find" aria-label="Find in this PDF">
      <form className="pdf-find-form" onSubmit={findInPdf}>
        <label>Find in this PDF<input type="search" value={pdfQuery} maxLength={220} required
          onChange={event => setPdfQuery(event.target.value)} placeholder="Search extracted text across pages" /></label>
        <button disabled={searchBusy || !pdfQuery.trim()}>Find</button>
      </form>
      {searchBusy && <p role="status">Searching PDF…</p>}
      {searchError && <p role="alert" className="message">{searchError}</p>}
      {pdfSearch && <>
        <p role="status">{pdfSearch.matches.length === 0 ? `No passages containing “${pdfSearch.query}”.` :
          `${pdfSearch.truncated ? "First " : ""}${pdfSearch.matches.length} ${pdfSearch.matches.length === 1 ? "match" : "matches"} for “${pdfSearch.query}”`}</p>
        {pdfSearch.matches.length > 0 && <ol className="passages pdf-find-results">{pdfSearch.matches.map(hit => <li key={hit.id}>
          <button type="button" className="outline" aria-pressed={selected?.id === hit.id}
            onClick={() => void selectPassage(hit.id, true)}><strong>Page {hit.page_number}</strong> {hit.excerpt}</button>
        </li>)}</ol>}
      </>}
    </section>
    <div className="reader-grid">
    <div className="reader-stage">
    {summaries.length > 0 && <div className="reader-page-control">
      <label>PDF page<select aria-label="PDF page" value={number} onChange={event => changePage(Number(event.target.value))}>
        {summaries.map(item => <option key={item.number} value={item.number}>{item.number} of {summaries.length}</option>)}
      </select></label>
      {summaries.length > 1 && <div className="actions">
        <button type="button" className="outline" disabled={pageIndex <= 0}
          onClick={() => changePage(summaries[pageIndex - 1].number)}>Previous</button>
        <button type="button" className="outline" disabled={pageIndex < 0 || pageIndex >= summaries.length - 1}
          onClick={() => changePage(summaries[pageIndex + 1].number)}>Next</button>
      </div>}
    </div>}
    {current && <>
      {warnings[current.quality] && <p role="status">{warnings[current.quality]}</p>}
      <div className="pdf-preview" ref={preview}>
        {/* A private same-origin URL requires the browser's session cookie. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={endpoint + "/pages/" + number + "/image"} alt={"Source PDF page " + number}
          width={current.width} height={current.height} />
        {selected?.boxes.map(([x0, y0, x1, y1], index) => <span aria-hidden="true" key={index} ref={index === 0 ? mark : undefined}
          className="pdf-region" style={{
            left: x0 * 100 + "%", top: y0 * 100 + "%", width: (x1 - x0) * 100 + "%", height: (y1 - y0) * 100 + "%",
          }} />)}
      </div>
    </>}
    </div>
    <aside className="panel reader-context" aria-label="Passage details">
      {selected ? <div className="passage-note">
        <h3>Selected passage · page {selected.page_number}</h3>
        <blockquote>{selected.excerpt}</blockquote>
        {selected.boxes.length ? <button type="button" onClick={() => mark.current?.scrollIntoView({ block: "center" })}>
          Jump to highlight
        </button> : <p>The passage is on this page. Its exact position is unavailable.</p>}
        <div className="actions passage-actions">
          <button type="button" className="outline" onClick={() => void copyPassage(selected.id)}>Copy passage link</button>
          <a href={"/?" + new URLSearchParams({ ...base, passage: selected.id })}>Permanent link</a>
        </div>
        {copyResult?.id === selected.id && <p role="status" className="muted">{copyResult.message}</p>}
        {!!selected.annotations.length && <ul>
          {selected.annotations.map(note => <li key={note.id}>{note.body}</li>)}
        </ul>}
        <details><summary>Add PDF note</summary>
          <form key={selected.id} onSubmit={event => annotate(event, selected)}>
            <label>Note on this passage<textarea name="note" maxLength={4000} required /></label>
            <button disabled={annotationBusy}>Save PDF note</button>
          </form>
        </details>
        {savedNotePassage === selected.id && <p role="status">PDF note saved.</p>}
        {!!selected.annotations.length && <button className="outline" type="button" onClick={onOpenNotes}>View PDF notes</button>}
      </div> : null}
      {!!current?.passages.length && <section className="page-passages" aria-label="Page passages">
        <h3>Page passages</h3>
        <label>Filter passages on this page<input type="search" value={passageFilter}
          onChange={event => setPassageFilter(event.target.value)} placeholder="Type a word or phrase" /></label>
        {filter.length > 0 && <p role="status" className="muted">{matchingPassages.length
          ? `${matchingPassages.length} matching ${matchingPassages.length === 1 ? "passage" : "passages"}`
          : "No passages on this page match your filter."}</p>}
        {matchingPassages.length > 0 && <ol className="passages">{matchingPassages.map(passage => <li key={passage.id}>
          <button type="button" className="outline" aria-pressed={selected?.id === passage.id}
            onClick={() => selectPassage(passage.id)}>{passage.excerpt}</button>
        </li>)}</ol>}
      </section>}
      {current?.passages.length === 0 && <p className="muted">No searchable passages on this page.</p>}
    </aside>
    </div>
    <section className="panel reader-evidence">
      <EvidenceReview endpoint={endpoint} base={base} passage={selected} sourceRevision={sourceRevision} />
    </section>
  </div>;
}
