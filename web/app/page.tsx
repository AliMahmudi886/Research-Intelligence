"use client";

import { FormEvent, useEffect, useState } from "react";
import DocumentReader, { type Anchor, readAnchor } from "./document-reader";
import ProjectResearch from "./project-research";
import ComparisonWorkspace from "./comparison-workspace";
import Opportunities from "./opportunities";
import LiteratureWorkspace from "./literature-workspace";

type Project = { id: string; name: string; question: string; criteria: string };
type Fields = {
  title?: string[]; URL?: string; "container-title"?: string[];
  published?: { "date-parts"?: number[][] };
};
type Candidate = {
  provider: "crossref" | "acl_manifest"; provider_id: string; doi: string | null;
  fields: Fields; checked_at: string | null;
};
type Screening = "pending" | "included" | "excluded";
type Paper = {
  id: string; doi: string | null; fields: Fields; bookmarked: boolean; screening: Screening;
  rights_basis: string; source_update_events: unknown[]; sources: { provider: string }[]; provenance: unknown;
  refresh_status?: "ok" | "partial";
};
type ReadingList = { id: string; name: string; papers: string[] };
type SearchPage = { items: Candidate[]; next_cursor: string | null; status: string };
type Message = { text: string; error?: boolean };

class RequestFailure extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(path: string, method = "GET", data?: object): Promise<T> {
  const response = await fetch("/v1" + path, {
    method,
    headers: data ? { "Content-Type": "application/json" } : undefined,
    body: data ? JSON.stringify(data) : undefined,
    cache: "no-store",
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const codes: Record<string, string> = {
      throttled: "Crossref is rate-limited. Try again shortly.",
      timeout: "Crossref timed out. Try again or use the ACL sample records.",
      unavailable: "Crossref is currently unavailable. Try again later.",
      missing: "Crossref did not return a record for this DOI.",
      invalid_doi: "Enter a valid DOI or DOI link.",
      invalid_cursor: "This result page expired. Run the search again.",
      invalid_secret: "The workspace secret did not match.",
      source_version_review_required: "The source version changed and needs manual review.",
    };
    const code = typeof result?.detail === "string" ? result.detail : result?.detail?.code;
    throw new RequestFailure(response.status, codes[code] || "The request could not be completed.");
  }
  return result as T;
}

function safeLink(value?: string) {
  try {
    const url = new URL(value || "");
    if (["http:", "https:"].includes(url.protocol)) return url.href;
  } catch {}
  return undefined;
}

function title(fields: Fields) {
  return typeof fields.title?.[0] === "string" ? fields.title[0] : "Untitled publication";
}

function date(value: string) {
  return new Date(value).toLocaleString();
}

function notice(error: unknown): Message {
  return { text: error instanceof Error ? error.message : "The request failed.", error: true };
}

export default function Home() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [authenticated, setAuthenticated] = useState(false);
  const [anchor, setAnchor] = useState<Anchor>();
  const [projectId, setProjectId] = useState("");
  const [message, setMessage] = useState<Message>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const requested = readAnchor();
    setAnchor(requested);
    request<Project[]>("/projects").then(rows => {
      setAuthenticated(true);
      setProjects(rows);
      setProjectId(rows.find(row => row.id === requested?.project)?.id || rows[0]?.id || "");
    }).catch(error => {
      if (!(error instanceof RequestFailure && error.status === 401)) setMessage(notice(error));
      setProjects([]);
    });
  }, []);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const secret = new FormData(form).get("secret");
    setBusy(true);
    setMessage(undefined);
    try {
      await request("/session", "POST", { secret });
      form.reset();
      const rows = await request<Project[]>("/projects");
      setProjects(rows);
      setProjectId(rows.find(row => row.id === anchor?.project)?.id || rows[0]?.id || "");
      setAuthenticated(true);
    } catch (error) { setMessage(notice(error)); }
    finally { setBusy(false); }
  }

  async function signOut() {
    setBusy(true);
    try {
      await request("/session", "DELETE");
      setAuthenticated(false);
      setProjects([]);
      setProjectId("");
    } catch (error) { setMessage(notice(error)); }
    finally { setBusy(false); }
  }

  async function saveProject(data: Omit<Project, "id">, id?: string) {
    const updated = await request<Project>(id ? "/projects/" + id : "/projects", id ? "PUT" : "POST", data);
    setProjects(current => [...(current || []).filter(p => p.id !== updated.id), updated]
      .sort((a, b) => a.name.localeCompare(b.name)));
    setProjectId(updated.id);
  }

  const project = projects?.find(item => item.id === projectId);

  return <>
    <a className="skip" href="#content">Skip to content</a>
    <header className="top"><div className="shell">
      <a className="brand" href="/">Research Intelligence</a>
      {authenticated && <button className="outline" disabled={busy} onClick={signOut}>Sign out</button>}
    </div></header>
    <main id="content" className="shell">
      {message && <p role={message.error ? "alert" : "status"} className="message">{message.text}</p>}
      {projects === null ? <p role="status">Loading workspace…</p> : !authenticated ?
        <section className="panel sign-in">
          <h1>Open your workspace</h1>
          <form onSubmit={signIn}>
            <label>Local owner secret<input name="secret" type="password" autoComplete="current-password" maxLength={512} required /></label>
            <button disabled={busy}>Sign in</button>
          </form>
        </section> :
        <>
          <div className="workspace-head">
            <h1>Research workspace</h1>
            <label>Project<select aria-label="Project" value={projectId} onChange={event => setProjectId(event.target.value)}>
              <option value="">New project</option>
              {projects.map(row => <option value={row.id} key={row.id}>{row.name}</option>)}
            </select></label>
          </div>
          {project ? <Workspace key={project.id} project={project} saveProject={saveProject}
            anchor={anchor?.project === project.id ? anchor : undefined} /> :
            <section className="panel"><h2>Create a research project</h2><ProjectForm save={saveProject} /></section>}
        </>}
    </main>
  </>;
}

function ProjectForm({ project, save }: {
  project?: Project; save: (data: Omit<Project, "id">, id?: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setMessage(undefined);
    try {
      await save({ name: String(fields.get("name")), question: String(fields.get("question")),
        criteria: String(fields.get("criteria")) }, project?.id);
      setMessage({ text: "Project saved." });
    } catch (error) { setMessage(notice(error)); }
    finally { setBusy(false); }
  }
  return <form onSubmit={submit}>
    <label>Name<input name="name" defaultValue={project?.name} maxLength={120} required /></label>
    <label>Research question<textarea name="question" defaultValue={project?.question} maxLength={4000} required /></label>
    <label>Inclusion criteria<textarea name="criteria" defaultValue={project?.criteria} maxLength={4000} required /></label>
    <button disabled={busy}>{project ? "Save project" : "Create project"}</button>
    {message && <p role={message.error ? "alert" : "status"} className="message">{message.text}</p>}
  </form>;
}

function Workspace({ project, saveProject, anchor }: {
  project: Project; saveProject: (data: Omit<Project, "id">, id?: string) => Promise<void>; anchor?: Anchor;
}) {
  const [papers, setPapers] = useState<Paper[] | null>(null);
  const [lists, setLists] = useState<ReadingList[]>([]);
  const [selectedList, setSelectedList] = useState("");
  const [readerPaper, setReaderPaper] = useState(anchor?.paper || "");
  const [query, setQuery] = useState("");
  const [searchText, setSearchText] = useState("");
  const [mode, setMode] = useState("search");
  const [results, setResults] = useState<Candidate[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [message, setMessage] = useState<Message>();
  const [busy, setBusy] = useState(false);
  const base = "/projects/" + project.id;

  useEffect(() => {
    Promise.all([request<Paper[]>(base + "/papers"), request<ReadingList[]>(base + "/lists")])
      .then(([found, grouped]) => { setPapers(found); setLists(grouped); })
      .catch(error => { setMessage(notice(error)); setPapers([]); });
  }, [base]);

  async function action(run: () => Promise<void>) {
    setBusy(true);
    setMessage(undefined);
    try { await run(); }
    catch (error) { setMessage(notice(error)); }
    finally { setBusy(false); }
  }

  function discover(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = query.trim();
    if (!input) return;
    setResults(null);
    setCursor(null);
    setSearchText(input);
    void action(async () => {
      if (mode === "doi") {
        setResults([await request<Candidate>("/discovery/doi?" + new URLSearchParams({ doi: input }))]);
      } else {
        const page = await request<SearchPage>("/discovery/search?" + new URLSearchParams({ q: input }));
        setResults(page.items);
        setCursor(page.next_cursor);
        if (page.status === "partial") setMessage({ text: "Crossref returned partial results." });
      }
    });
  }

  function nextPage(nextCursor: string) {
    void action(async () => {
      const page = await request<SearchPage>("/discovery/search?" + new URLSearchParams({ q: searchText, cursor: nextCursor }));
      setResults(current => [...(current || []), ...page.items]);
      setCursor(page.next_cursor);
      if (page.status === "partial") setMessage({ text: "Crossref returned partial results." });
    });
  }

  function upsert(paper: Paper) {
    setPapers(current => [paper, ...(current || []).filter(item => item.id !== paper.id)]);
  }

  const shown = papers?.filter(paper => !selectedList || lists.find(list => list.id === selectedList)?.papers.includes(paper.id))
    .sort((a, b) => Number(b.bookmarked) - Number(a.bookmarked));

  return <>
    <div className="project-summary">
      <h2>{project.name}</h2><p>{project.question}</p>
      <details><summary>Inclusion criteria and project settings</summary>
        <ProjectForm project={project} save={saveProject} />
      </details>
    </div>
    {message && <p role={message.error ? "alert" : "status"} className="message">{message.text}</p>}
    <ProjectResearch project={project.id} lists={lists} />
    <ComparisonWorkspace project={project.id} papers={(papers || []).filter(paper => paper.screening !== "excluded")
      .map(paper => ({ id: paper.id, label: title(paper.fields) }))} />
    <Opportunities project={project.id} papers={(papers || []).filter(paper => paper.screening !== "excluded")
      .map(paper => ({ id: paper.id, label: title(paper.fields) }))} />
    <LiteratureWorkspace project={project.id} papers={(papers || []).filter(paper => paper.screening !== "excluded")
      .map(paper => ({ id: paper.id, label: title(paper.fields) }))} />
    <div className="grid">
      <section className="panel" aria-busy={busy}>
        <h2>Discover papers</h2>
        <form onSubmit={discover}>
          <div className="search-row">
            <label>Search by<select aria-label="Search by" value={mode} onChange={event => setMode(event.target.value)}>
              <option value="search">Title or keywords</option><option value="doi">DOI</option>
            </select></label>
            <label>{mode === "doi" ? "DOI or DOI link" : "Title or keywords"}
              <input value={query} onChange={event => setQuery(event.target.value)}
                minLength={2} maxLength={mode === "doi" ? 550 : 250} required />
            </label>
          </div>
          <div className="actions"><button disabled={busy}>Search Crossref</button>
            <button disabled={busy} className="outline" type="button" onClick={() => action(async () => {
              setCursor(null); setResults(await request<Candidate[]>("/discovery/acl"));
            })}>Load ACL samples</button></div>
        </form>
        {results?.length === 0 && <p>No matching records were returned.</p>}
        {results && <ul className="cards">{results.map((item, index) => <li key={item.provider + item.provider_id + index}>
          <h3>{title(item.fields)}</h3>
          <p className="muted">{item.provider === "crossref" ? "Crossref" : "ACL Anthology manifest"}
            {item.checked_at && " · Checked " + date(item.checked_at)}</p>
          <button className="outline" disabled={busy} onClick={() => action(async () => {
            upsert(await request<Paper>(base + "/papers", "POST", {
              provider: item.provider, provider_id: item.provider_id,
            }));
            setMessage({ text: "Paper saved to the library." });
          })}>Save to library</button>
        </li>)}</ul>}
        {cursor && <button className="outline" disabled={busy} onClick={() => nextPage(cursor)}>Load more</button>}
      </section>
      <section className="panel" aria-busy={busy}>
        <h2>Paper library</h2>
        <form className="inline" onSubmit={event => {
          event.preventDefault();
          const form = event.currentTarget;
          const name = new FormData(form).get("list");
          void action(async () => {
            await request(base + "/lists", "POST", { name });
            setLists(await request<ReadingList[]>(base + "/lists"));
            form.reset();
          });
        }}>
          <label>New reading list<input name="list" maxLength={120} required /></label>
          <button className="outline" disabled={busy}>Create list</button>
        </form>
        {lists.length > 0 && <label>Show list<select aria-label="Show list" value={selectedList} onChange={event => setSelectedList(event.target.value)}>
          <option value="">All papers</option>
          {lists.map(list => <option key={list.id} value={list.id}>{list.name}</option>)}
        </select></label>}
        {shown === undefined ? <p role="status">Loading papers…</p> :
          shown.length === 0 ? <p>{selectedList ? "This list is empty." : "Save a paper to start your library."}</p> :
          <ul className="cards">{shown.map(paper => <li key={paper.id}>
            <h3>{title(paper.fields)}</h3>
            <p className="muted">{paper.sources.some(source => source.provider === "demo_fixture") ? "Synthetic demo fixture" : "Source metadata"} · {paper.fields.published?.["date-parts"]?.[0]?.[0] ?? "Year unavailable"}</p>
            {(paper.doi || safeLink(paper.fields.URL)) && <a className="paper-link"
              href={paper.doi ? "https://doi.org/" + encodeURI(paper.doi).replace(/[?#]/g, c => encodeURIComponent(c)) :
                safeLink(paper.fields.URL)} target="_blank" rel="noreferrer">Open publication ↗</a>}
            <p className="muted">{paper.source_update_events.length ?
              "Source update reported. Inspect the event before using this record." : "No update reported in saved source observations."}</p>
            <div className="actions">
              <button className="outline" disabled={busy} aria-pressed={paper.bookmarked}
                onClick={() => action(async () => upsert(await request<Paper>(base + "/papers/" + paper.id, "PATCH",
                  { bookmarked: !paper.bookmarked, screening: paper.screening })))}>{paper.bookmarked ? "Bookmarked" : "Bookmark"}</button>
              <button disabled={busy || !paper.doi} className="outline" onClick={() => action(async () => {
                const updated = await request<Paper>(base + "/papers/" + paper.id + "/refresh", "POST");
                upsert(updated);
                setMessage({ text: updated.refresh_status === "partial" ?
                  "Crossref metadata was refreshed. Update notices could not be checked." : "Crossref source record checked." });
              })}>Check Crossref</button>
            </div>
            <label>Screening status<select aria-label="Screening status" value={paper.screening} disabled={busy} onChange={event => {
              const screening = event.target.value;
              void action(async () => upsert(await request<Paper>(base + "/papers/" + paper.id, "PATCH",
                { bookmarked: paper.bookmarked, screening })));
            }}><option value="pending">Pending</option><option value="included">Included</option><option value="excluded">Excluded</option></select></label>
            {lists.length > 0 && <label>Add to reading list<select aria-label="Add to reading list" value="" disabled={busy} onChange={event => {
              const target = event.target.value;
              if (target) void action(async () => {
                await request(base + "/lists/" + target + "/papers/" + paper.id, "PUT");
                setLists(await request<ReadingList[]>(base + "/lists"));
                setMessage({ text: "Paper added to the reading list." });
              });
            }}><option value="">Choose a list</option>
              {lists.map(list => <option key={list.id} value={list.id} disabled={list.papers.includes(paper.id)}>{list.name}</option>)}
            </select></label>}
            <details><summary>Source records and rights</summary>
              <p>Access: metadata and publication link only.</p>
              <pre>{JSON.stringify({ provenance: paper.provenance, records: paper.sources, updates: paper.source_update_events }, null, 2)}</pre>
            </details>
            <button type="button" className="outline reader-toggle" aria-expanded={readerPaper === paper.id}
              onClick={() => setReaderPaper(readerPaper === paper.id ? "" : paper.id)}>
              {readerPaper === paper.id ? "Close PDF reader" : "Open PDF reader"}
            </button>
            {readerPaper === paper.id && <DocumentReader project={project.id} paper={paper.id}
              anchor={anchor?.paper === paper.id ? anchor : undefined}
              sourceRevision={JSON.stringify(paper.source_update_events)} />}
          </li>)}</ul>}
      </section>
    </div>
  </>;
}
