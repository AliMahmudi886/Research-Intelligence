"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import type { Anchor } from "./document-reader";

type Option = { id: string; label: string };
type Note = { id: string; title: string; body: string; version: number };
type Citation = { paper_id: string; passage_id: string | null };
type Content = { title: string; body: string; citations: Citation[] };
type Summary = { id: string; title: string; revision: number };
type Source = Citation & {
  bibliography: { title: string; doi: string | null; year: number | null };
  document_id?: string; run_id?: string; page?: number; source_notice_count: number;
};
type Draft = Summary & {
  digest: string; content: Content; sources_current: boolean; approved: boolean; sources: Source[];
  history: { revision: number; digest: string; title: string; was_approved: boolean }[];
};
type Passage = { passage_id: string; page: number; excerpt: string };
type PdfNote = {
  id: string; body: string; excerpt: string; filename: string; page_number: number;
  paper_id: string; document_id: string; run_id: string; passage_id: string;
};
type PdfNotesPage = { notes: PdfNote[]; previous_offset: number | null; next_offset: number | null };
const emptyNoteFilters = { q: "", paper: "" };

function noteFiltersQuery(filters: typeof emptyNoteFilters) {
  const params = new URLSearchParams();
  if (filters.q) params.set("q", filters.q);
  if (filters.paper) params.set("paper_id", filters.paper);
  return params;
}

const messages: Record<string, string> = {
  draft_revision_conflict: "A newer draft revision exists. Reopen this draft.",
  draft_revision_missing: "This saved revision is unavailable.",
  draft_sources_changed: "Sources changed. Save a new revision and review it.",
  draft_approval_required: "Approve this saved revision before downloading.",
  citation_unavailable: "A citation is outside this project, unavailable, or superseded.",
  note_version_conflict: "This note changed. Reload the notes before editing it.",
  annotation_edit_conflict: "This PDF note changed in another view. Copy your edits if needed, then cancel to load the latest text.",
};

async function send<T>(url: string, method = "GET", data?: object): Promise<T> {
  const response = await fetch(url, {
    method, cache: "no-store", headers: data ? { "Content-Type": "application/json" } : undefined,
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) throw new Error(messages[result?.detail] || "The workspace request could not be completed.");
  return result as T;
}

function sourceHref(project: string, source: Source) {
  return "/?" + new URLSearchParams({
    project, paper: source.paper_id, document: source.document_id || "",
    run: source.run_id || "", passage: source.passage_id || "",
  });
}

export default function LiteratureWorkspace({ project, papers, libraryPapers, visible, onOpenCitation }: {
  project: string; papers: Option[]; libraryPapers: Option[]; visible: boolean; onOpenCitation: (anchor: Anchor) => void;
}) {
  const endpoint = "/v1/projects/" + project + "/workspace";
  const [list, setList] = useState<Summary[]>([]);
  const [active, setActive] = useState<Draft>();
  const [create, setCreate] = useState(false);
  const [draftSeed, setDraftSeed] = useState<Content>();
  const [seedError, setSeedError] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    send<Summary[]>(endpoint + "/drafts").then(rows => { if (!cancelled) setList(rows); })
      .catch(error => { if (!cancelled) setError(error.message); });
    return () => { cancelled = true; };
  }, [endpoint]);

  async function draftFromNote(note: PdfNote) {
    if (busy || create) return;
    setBusy(true);
    setSeedError("");
    setError("");
    try {
      const source = await send<{ bibliography: Source["bibliography"]; passages: Passage[] }>(
        endpoint + "/citation-options?" + new URLSearchParams({ paper_id: note.paper_id }),
      );
      const reviewed = source.passages.find(passage => passage.passage_id === note.passage_id);
      setDraftSeed({
        title: Array.from(source.bibliography.title).slice(0, 160).join(""),
        body: note.body,
        citations: [{ paper_id: note.paper_id, passage_id: reviewed?.passage_id ?? null }],
      });
      setCreate(true);
    } catch (problem) { setSeedError((problem as Error).message); }
    finally { setBusy(false); }
  }

  async function action(path: string, data?: object) {
    setBusy(true);
    setError("");
    try {
      const row = await send<Draft>(endpoint + "/drafts" + path, data ? "POST" : "GET", data);
      setActive(row);
      setCreate(false);
      if (data) setList(current => [{ id: row.id, title: row.content.title, revision: row.revision },
        ...current.filter(item => item.id !== row.id)]);
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  async function download(path: string, name: string) {
    setBusy(true);
    setError("");
    try {
      const response = await fetch(endpoint + path, { cache: "no-store" });
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        throw new Error(messages[problem?.detail] || "The download could not be completed.");
      }
      const href = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a");
      anchor.href = href; anchor.download = name;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (error) {
      setError((error as Error).message);
      if (active && path.endsWith("&digest=" + active.digest)) {
        const updated = await send<Draft>(endpoint + "/drafts/" + active.id).catch(() => undefined);
        if (updated) setActive(updated);
      }
    } finally { setBusy(false); }
  }

  return <>
    <PdfNotes project={project} endpoint={endpoint + "/pdf-notes"} papers={libraryPapers}
      visible={visible} onOpenCitation={onOpenCitation} onDraftFromNote={draftFromNote}
      draftUnavailable={busy || create} draftError={seedError} />
    <ProjectNotes endpoint={endpoint + "/notes"} />
    <section className="panel comparison-panel literature-panel" aria-label="Literature review">
      <h2>Literature review</h2>
      <div className="actions">
        {list.length > 0 && <label>Draft<select aria-label="Literature draft" value={active?.id || ""} disabled={busy || create}
          onChange={event => {
            if (event.target.value) void action("/" + event.target.value);
            else setActive(undefined);
          }}>
          <option value="">Choose a draft</option>
          {list.map(row => <option key={row.id} value={row.id}>{row.title} · revision {row.revision}</option>)}
        </select></label>}
        <button type="button" className="outline" aria-expanded={create} disabled={busy}
          onClick={() => { setDraftSeed(undefined); setCreate(!create); }}>{create ? "Close new draft" : "New literature draft"}</button>
        <button type="button" className="outline" disabled={busy || !papers.length}
          onClick={() => download("/bibliography", "project-library.bib")}>Download library BibTeX</button>
      </div>
      {error && <p role="alert" className="message">{error}</p>}
      {create && <DraftForm endpoint={endpoint} papers={papers} initial={draftSeed} busy={busy} submit={data => action("", data)} />}
      {active && <div className="literature-current">
        <h3>{active.content.title}</h3>
        <p>Revision {active.revision} · {active.approved ? "Approved" : "Unapproved"}</p>
        <p className="muted review-digest">{active.digest}</p>
        {!active.sources_current && <p role="status">The source snapshot changed. Save a new revision to review it.</p>}
        <div className="literature-preview" aria-label="Saved draft text">{active.content.body}</div>
        {active.sources.length > 0 && <ol>{active.sources.map((row, i) => <li key={i}>
          {row.bibliography.title}{row.bibliography.year && " · " + row.bibliography.year}
          {row.passage_id && <> · <a href={sourceHref(project, row)}>Open source · page {row.page}</a></>}
          {row.source_notice_count > 0 && " · Source notice recorded"}
        </li>)}</ol>}
        {!active.approved && active.sources_current && <form key={active.digest} onSubmit={event => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          if (fields.get("rights")) void action("/" + active.id + "/approval", {
            revision: active.revision, digest: active.digest, rights_attested: true,
          });
        }}>
          <label className="check"><input name="rights" type="checkbox" required />
            I reviewed this saved revision and have permission to export its text.
          </label>
          <button disabled={busy}>Approve saved revision</button>
        </form>}
        <div className="actions">
          <button type="button" className="outline" disabled={busy} onClick={() => action("/" + active.id)}>Refresh draft</button>
          <button type="button" disabled={busy || !active.approved} onClick={() => download(
            "/drafts/" + active.id + "/markdown?revision=" + active.revision + "&digest=" + active.digest,
            "literature-review-r" + active.revision + ".md",
          )}>Download approved Markdown</button>
        </div>
        <details><summary>Edit and save a new revision</summary>
          <DraftForm key={active.digest} endpoint={endpoint} papers={papers} busy={busy}
            existing={active} submit={data => action("/" + active.id + "/revisions", data)} />
        </details>
        <RevisionHistory key={active.digest} draft={active} endpoint={endpoint} papers={libraryPapers} />
      </div>}
      <details>
        <summary>Workspace and export settings</summary>
        <p>Local workspace. Markdown uses authored text and citation links. Library BibTeX includes permitted bibliographic metadata.</p>
      </details>
    </section>
  </>;
}

function RevisionHistory({ draft, endpoint, papers }: { draft: Draft; endpoint: string; papers: Option[] }) {
  const [picked, setPicked] = useState("");
  const [previous, setPrevious] = useState<{ revision: number; content: Content }>();
  const [error, setError] = useState("");
  const earlier = draft.history.filter(row => row.revision < draft.revision);

  useEffect(() => {
    if (!picked) return;
    let active = true;
    send<{ revision: number; content: Content }>(`${endpoint}/drafts/${draft.id}/revisions/${picked}`)
      .then(row => { if (active) setPrevious(row); })
      .catch(problem => { if (active) setError(problem.message); });
    return () => { active = false; };
  }, [draft.id, endpoint, picked]);

  function changes(from: Citation[], to: Citation[]) {
    return to.filter(item => !from.some(other => other.paper_id === item.paper_id && other.passage_id === item.passage_id));
  }

  const added = previous ? changes(previous.content.citations, draft.content.citations) : [];
  const removed = previous ? changes(draft.content.citations, previous.content.citations) : [];

  return <details><summary>Revision history</summary>
    {earlier.length ? <label>Compare with earlier revision<select value={picked} onChange={event => {
      setPrevious(undefined);
      setError("");
      setPicked(event.target.value);
    }}>
      <option value="">Choose a revision</option>
      {earlier.map(row => <option key={row.revision} value={row.revision}>
        Revision {row.revision} · {row.title}{row.was_approved && " · Approval recorded"}
      </option>)}
    </select></label> : <p>This draft has one saved revision.</p>}
    {picked && !previous && !error && <p role="status">Loading saved revision…</p>}
    {error && <p role="alert" className="message">{error}</p>}
    {previous && <div className="revision-comparison" aria-label="Saved revision comparison">
      <div className="revision-columns">
        {[previous, draft].map(({ revision, content }) => <section key={revision} aria-label={`Revision ${revision}`}>
          <h4>Revision {revision} · {revision === draft.revision ? "Current" : "Earlier"}</h4>
          <h5>{content.title}</h5>
          <div className="literature-preview">{content.body}</div>
        </section>)}
      </div>
      <h4>Citation changes</h4>
      {added.length || removed.length ? <ul>{([["Added", added], ["Removed", removed]] as const).flatMap(([label, rows]) =>
        rows.map(row => <li key={`${label}:${row.paper_id}:${row.passage_id}`}>
          <strong>{label}</strong> · {papers.find(paper => paper.id === row.paper_id)?.label || "Stored publication"}
          {row.passage_id ? " · Reviewed passage" : " · Publication metadata"}
        </li>))}</ul> : <p>No citation changes.</p>}
    </div>}
  </details>;
}

function PdfNotes({ project, endpoint, papers, visible, onOpenCitation, onDraftFromNote, draftUnavailable, draftError }: {
  project: string; endpoint: string; papers: Option[]; visible: boolean; onOpenCitation: (anchor: Anchor) => void;
  onDraftFromNote: (note: PdfNote) => Promise<void>; draftUnavailable: boolean; draftError: string;
}) {
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState<PdfNotesPage>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [formFilters, setFormFilters] = useState(emptyNoteFilters);
  const [filters, setFilters] = useState(emptyNoteFilters);
  const [editing, setEditing] = useState("");
  const [editError, setEditError] = useState("");
  const [saving, setSaving] = useState(false);
  const [editStatus, setEditStatus] = useState("");
  const filtered = !!(filters.q || filters.paper);

  useEffect(() => {
    if (!visible) return;
    let active = true;
    setResult(undefined);
    setError("");
    const params = noteFiltersQuery(filters);
    params.set("offset", String(offset));
    send<PdfNotesPage>(endpoint + "?" + params)
      .then(data => { if (active) setResult(data); })
      .catch(error => { if (active) setError(error.message); });
    return () => { active = false; };
  }, [endpoint, filters, offset, retry, visible]);

  async function savePdfNote(event: FormEvent<HTMLFormElement>, note: PdfNote) {
    event.preventDefault();
    if (saving) return;
    const body = String(new FormData(event.currentTarget).get("body") || "").trim();
    if (!body) {
      setEditError("Enter text for the PDF note.");
      return;
    }
    setSaving(true);
    setEditError("");
    const url = `/v1/projects/${project}/papers/${note.paper_id}/documents/${note.document_id}` +
      `/runs/${note.run_id}/passages/${note.passage_id}/annotations/${note.id}`;
    try {
      await send(url, "PUT", { body, expected_body: note.body });
      setEditing("");
      setEditStatus("PDF note updated.");
      setRetry(value => value + 1);
    } catch (problem) { setEditError((problem as Error).message); }
    finally { setSaving(false); }
  }

  return <section className="panel literature-panel" aria-label="PDF notes">
    <h2>PDF notes</h2>
    <form className="pdf-find-form pdf-note-filters" onSubmit={event => {
      event.preventDefault();
      setOffset(0);
      setFilters({ ...formFilters, q: formFilters.q.trim() });
    }}>
      <label>Search notes and quoted text<input type="search" value={formFilters.q} maxLength={220}
        onChange={event => setFormFilters({ ...formFilters, q: event.target.value })} /></label>
      <label>Paper<select value={formFilters.paper}
        onChange={event => setFormFilters({ ...formFilters, paper: event.target.value })}>
        <option value="">All papers</option>
        {papers.map(paper => <option key={paper.id} value={paper.id}>{paper.label}</option>)}
      </select></label>
      <button disabled={!!editing}>Search PDF notes</button>
      {(filtered || formFilters.q || formFilters.paper) && <button className="outline" type="button" disabled={!!editing} onClick={() => {
        setFormFilters(emptyNoteFilters);
        setFilters(emptyNoteFilters);
        setOffset(0);
      }}>Clear filters</button>}
    </form>
    {editStatus && <p role="status">{editStatus}</p>}
    {draftError && <p role="alert" className="message">{draftError}</p>}
    {!result && !error && <p role="status">Loading PDF notes…</p>}
    {error && <>
      <p role="alert" className="message">{error}</p>
      <button className="outline" type="button" onClick={() => setRetry(value => value + 1)}>Retry</button>
    </>}
    {result && <>
      {filtered && <p role="status">{result.notes.length ? "Showing matching PDF notes." : "No PDF notes match these filters."}</p>}
      {!filtered && result.notes.length === 0 && <p>No PDF notes here. Select a passage in the reader to add a note.</p>}
      {result.notes.length > 0 && <p><a className="passage-link" href={endpoint + "/markdown?" + noteFiltersQuery(filters)} download>
        {filtered ? "Download matching notes as Markdown" : "Download PDF notes as Markdown"}
      </a></p>}
      {result.notes.length > 0 && <ul className="research-hits pdf-notes-list">{result.notes.map(note => {
        const anchor = { project, paper: note.paper_id, document: note.document_id, run: note.run_id, passage: note.passage_id };
        return <li key={note.id}>
          <strong>{papers.find(paper => paper.id === note.paper_id)?.label || note.filename}</strong>
          <blockquote>{note.excerpt}</blockquote>
          {editing === note.id ? <form className="literature-form" onSubmit={event => void savePdfNote(event, note)}>
            <label>PDF note text<textarea name="body" maxLength={4000} defaultValue={note.body} required disabled={saving} /></label>
            {editError && <p role="alert" className="message">{editError}</p>}
            <div className="actions">
              <button disabled={saving}>Save changes</button>
              <button type="button" className="outline" disabled={saving} onClick={() => {
                setEditing("");
                if (editError) setRetry(value => value + 1);
              }}>Cancel</button>
            </div>
          </form> : <>
            <p className="pdf-note-body">{note.body}</p>
            <div className="actions">
              <a className="passage-link" href={"/?" + new URLSearchParams(anchor)} onClick={event => {
                if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
                event.preventDefault();
                onOpenCitation(anchor);
              }}>Open highlight · page {note.page_number}</a>
              <button className="outline" type="button" disabled={!!editing} onClick={() => {
                setEditError("");
                setEditStatus("");
                setEditing(note.id);
              }}>Edit PDF note</button>
              <button className="outline" type="button" disabled={draftUnavailable || !!editing}
                onClick={() => void onDraftFromNote(note)}>Start draft from note</button>
            </div>
          </>}
        </li>;
      })}</ul>}
      {(result.previous_offset !== null || result.next_offset !== null) && <div className="actions">
        {result.previous_offset !== null && <button className="outline" type="button" disabled={!!editing}
          onClick={() => setOffset(result.previous_offset ?? 0)}>Newer PDF notes</button>}
        {result.next_offset !== null && <button className="outline" type="button" disabled={!!editing}
          onClick={() => setOffset(result.next_offset ?? offset)}>Older PDF notes</button>}
      </div>}
    </>}
  </section>;
}

function DraftForm({ endpoint, papers, existing, initial, busy, submit }: {
  endpoint: string; papers: Option[]; existing?: Draft; initial?: Content; busy: boolean; submit: (data: object) => void;
}) {
  const [paper, setPaper] = useState("");
  const [passage, setPassage] = useState("");
  const [options, setOptions] = useState<Passage[]>([]);
  const [allowed, setAllowed] = useState(false);
  const content = existing?.content ?? initial;
  const [citations, setCitations] = useState(content?.citations || []);
  const [error, setError] = useState("");
  const titleField = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (initial) titleField.current?.focus();
  }, [initial]);
  useEffect(() => {
    let cancelled = false;
    setOptions([]); setPassage(""); setAllowed(false); setError("");
    if (paper) send<{ passages: Passage[] }>(endpoint + "/citation-options?" + new URLSearchParams({ paper_id: paper }))
      .then(rows => { if (!cancelled) { setOptions(rows.passages); setAllowed(true); } })
      .catch(error => { if (!cancelled) setError(error.message); });
    return () => { cancelled = true; };
  }, [endpoint, paper]);

  return <form className="literature-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    submit({ title: fields.get("title"), body: fields.get("body"), expected_revision: existing?.revision || 0, citations });
  }}>
    <label>Draft title<input ref={titleField} aria-label="Draft title" name="title" maxLength={160} defaultValue={content?.title} required /></label>
    <label>Draft text<textarea aria-label="Draft text" name="body" maxLength={24000} defaultValue={content?.body} required /></label>
    <fieldset><legend>Citations</legend>
      <label>Citation paper<select aria-label="Citation paper" value={paper} onChange={event => setPaper(event.target.value)}>
        <option value="">Choose a paper</option>
        {papers.map(row => <option value={row.id} key={row.id}>{row.label}</option>)}
      </select></label>
      <label>Citation passage<select aria-label="Citation passage" value={passage} onChange={event => setPassage(event.target.value)}>
        <option value="">Publication metadata</option>
        {options.map(row => <option value={row.passage_id} key={row.passage_id}>Page {row.page} · {row.excerpt}</option>)}
      </select></label>
      {error && <p role="alert">{error}</p>}
      <button className="outline" type="button" disabled={!allowed || citations.length >= 30} onClick={() => {
        if (!citations.some(ref => ref.paper_id === paper && ref.passage_id === (passage || null))) {
          setCitations([...citations, { paper_id: paper, passage_id: passage || null }]);
        }
      }}>Attach citation</button>
      <ol>{citations.map((row, index) => <li key={row.paper_id + row.passage_id}>
        {papers.find(paper => paper.id === row.paper_id)?.label || "Stored publication"}
        {row.passage_id ? " · Reviewed passage" : " · Publication metadata"}{" "}
        <button className="outline" type="button" onClick={() => setCitations(citations.filter((_, n) => n !== index))}>
          Remove citation
        </button>
      </li>)}</ol>
    </fieldset>
    <button disabled={busy}>{existing ? "Save new revision" : "Save literature draft"}</button>
  </form>;
}

function ProjectNotes({ endpoint }: { endpoint: string }) {
  const [notes, setNotes] = useState<Note[]>([]);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function reload() {
    try { setNotes(await send<Note[]>(endpoint)); }
    catch (error) { setError((error as Error).message); }
  }
  useEffect(() => { void reload(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [endpoint]);
  const active = notes.find(row => row.id === selected);
  return <section className="panel comparison-panel literature-panel" aria-label="Project notes">
    <h2>Project notes</h2>
    <label>Note<select aria-label="Project note" value={selected} onChange={event => setSelected(event.target.value)}>
      <option value="">New note</option>
      {notes.map(note => <option value={note.id} key={note.id}>{note.title}</option>)}
    </select></label>
    {error && <p role="alert" className="message">{error}</p>}
    <form className="literature-form" key={selected + ":" + (active?.version || 0)} onSubmit={async event => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setBusy(true); setError("");
      try {
        const row = await send<Note>(active ? endpoint + "/" + active.id : endpoint, active ? "PUT" : "POST", {
          title: fields.get("title"), body: fields.get("body"), expected_version: active?.version || 0,
        });
        setNotes(current => [row, ...current.filter(note => note.id !== row.id)]);
        setSelected(row.id);
      } catch (error) { setError((error as Error).message); }
      finally { setBusy(false); }
    }}>
      <label>Note title<input aria-label="Note title" name="title" maxLength={160} defaultValue={active?.title} required /></label>
      <label>Note text<textarea aria-label="Note text" name="body" maxLength={24000} defaultValue={active?.body} required /></label>
      <div className="actions"><button disabled={busy}>Save project note</button>
        <button className="outline" type="button" disabled={busy} onClick={() => reload()}>Reload notes</button></div>
    </form>
  </section>;
}
