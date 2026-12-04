"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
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
  rights_basis: string; source_update_events: unknown[]; sources: { provider: string; provider_id: string }[]; provenance: unknown;
  refresh_status?: "ok" | "partial";
};
type ReadingList = { id: string; name: string; papers: string[] };
type PdfStatus = "queued" | "processing" | "ready" | "partial" | "failed" | "unavailable";
const labelsByPdfStatus: Record<PdfStatus, string> = {
  queued: "PDF queued", processing: "PDF processing", ready: "PDF ready",
  partial: "Limited PDF text", failed: "PDF processing failed", unavailable: "PDF unavailable",
};
type SearchPage = { items: Candidate[]; next_cursor: string | null; status: string };
type Message = { text: string; error?: boolean };
const sections = [
  { id: "search", label: "Evidence search", icon: "search" },
  { id: "library", label: "Paper library", icon: "library" },
  { id: "compare", label: "Compare & explore", icon: "compare" },
  { id: "notes", label: "Notes & review", icon: "notes" },
  { id: "opportunities", label: "Opportunities", icon: "idea" },
] as const;
type Section = typeof sections[number]["id"];
type Icon = typeof sections[number]["icon"] | "brand" | "arrow" | "back";

function Glyph({ icon }: { icon: Icon }) {
  const paths: Record<Icon, string> = {
    brand: "M5 4h9l5 5v11H5z M14 4v5h5 M8 13h8 M8 16h6",
    search: "M21 21l-4.3-4.3 M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
    library: "M4 5h4v14H4z M11 5h4v14h-4z M17 6l3-1 4 13-3 1z",
    compare: "M9 5H3v6 M3 5l7 7 M15 19h6v-6 M21 19l-7-7",
    notes: "M15 4H5v16h14v-7 M12 14l1-4 6-6 3 3-6 6z",
    idea: "M9 18h6 M10 22h4 M8 15c0-2-3-3-3-7a7 7 0 0 1 14 0c0 4-3 5-3 7",
    arrow: "M5 12h14 m-6-6 6 6-6 6",
    back: "M19 12H5 m6-6-6 6 6 6",
  };
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"
    strokeLinejoin="round" aria-hidden="true"><path d={paths[icon]} /></svg>;
}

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
    function restoreProject() {
      const requested = readAnchor();
      setAnchor(requested);
      if (requested) setProjectId(requested.project);
    }
    window.addEventListener("popstate", restoreProject);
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
    return () => window.removeEventListener("popstate", restoreProject);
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
      const requested = readAnchor();
      setAnchor(requested);
      setProjectId(rows.find(row => row.id === requested?.project)?.id || rows[0]?.id || "");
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

  function switchProject(id: string) {
    window.history.replaceState(null, "", "/");
    setAnchor(undefined);
    setProjectId(id);
  }

  const project = projects?.find(item => item.id === projectId);

  return <>
    <a className="skip" href="#content">Skip to content</a>
    <header className="top"><div className="shell">
      <a className="brand" href="/"><span className="brand-mark"><Glyph icon="brand" /></span>Research Intelligence</a>
      {authenticated && <div className="account-controls">
        <label className="project-switcher">Project<select aria-label="Project" value={projectId}
          onChange={event => switchProject(event.target.value)}>
          <option value="">New project</option>
          {projects?.map(row => <option value={row.id} key={row.id}>{row.name}</option>)}
        </select></label>
        <button className="outline sign-out" disabled={busy} onClick={signOut}>Sign out</button>
      </div>}
    </div></header>
    <main id="content" className="shell">
      {message && <p role={message.error ? "alert" : "status"} className="message">{message.text}</p>}
      {projects === null ? <p role="status">Loading workspace…</p> : !authenticated ?
        <section className="panel sign-in">
          <span className="brand-mark"><Glyph icon="brand" /></span>
          <h1>Open your workspace</h1>
          <p>Enter the owner secret for this local workspace.</p>
          <form onSubmit={signIn}>
            <label>Local owner secret<input name="secret" type="password" autoComplete="current-password" maxLength={512} required /></label>
            <button disabled={busy}>Sign in</button>
          </form>
        </section> :
        project ? <Workspace key={project.id} project={project} saveProject={saveProject}
          anchor={anchor?.project === project.id ? anchor : undefined} /> :
          <section className="panel sign-in"><h1>Create a research project</h1><ProjectForm save={saveProject} /></section>}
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
  const [libraryFilter, setLibraryFilter] = useState("");
  const [pdfStatuses, setPdfStatuses] = useState<Record<string, PdfStatus> | null>(null);
  const [reader, setReader] = useState<{ paper: string; anchor?: Anchor } | undefined>(
    anchor ? { paper: anchor.paper, anchor } : undefined,
  );
  const [section, setSection] = useState<Section>("search");
  const readerHeading = useRef<HTMLHeadingElement>(null);


  useEffect(() => {
    function restoreReader() {
      const restored = readAnchor();
      const state = window.history.state;
      setReader(restored?.project === project.id ? { paper: restored.paper, anchor: restored } :
        state?.researchProject === project.id && typeof state.researchPaper === "string" ? { paper: state.researchPaper } : undefined);
    }
    window.addEventListener("popstate", restoreReader);
    return () => window.removeEventListener("popstate", restoreReader);
  }, [project.id]);

  useEffect(() => {
    if (reader) readerHeading.current?.focus({ preventScroll: true });
  }, [reader]);

  function openReader(paper: string, citation?: Anchor) {
    window.history.pushState({ researchProject: project.id, researchPaper: paper }, "",
      citation ? "/?" + new URLSearchParams(citation) : "/");
    setReader({ paper, anchor: citation });
    window.scrollTo(0, 0);
  }

  function closeReader() {
    if (window.history.state?.researchProject === project.id) window.history.back();
    else if (readAnchor()) window.history.replaceState(null, "", "/");
    setReader(undefined);
    window.scrollTo(0, 0);
  }

  function navigate(next: Section) {
    if (reader) closeReader();
    setSection(next);
    window.scrollTo(0, 0);
  }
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

  useEffect(() => {
    if (section !== "library" || reader) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const statuses = await request<Record<string, PdfStatus>>(base + "/paper-pdf-status");
        if (cancelled) return;
        setPdfStatuses(statuses);
        if (Object.values(statuses).some(status => status === "queued" || status === "processing")) {
          timer = setTimeout(refresh, 2000);
        }
      } catch {
        if (!cancelled) setPdfStatuses(null);
      }
    }
    void refresh();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [base, section, reader]);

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

  function saveCandidate(candidate: Candidate, openPDF: boolean) {
    void action(async () => {
      const paper = await request<Paper>(base + "/papers", "POST", {
        provider: candidate.provider, provider_id: candidate.provider_id,
      });
      upsert(paper);
      setMessage({ text: "Paper saved. Add an authorized PDF to search its text." });
      if (openPDF) openReader(paper.id);
    });
  }

  const queryInLibrary = libraryFilter.trim().toLocaleLowerCase();
  const shown = papers?.filter(paper => (!selectedList || lists.find(list => list.id === selectedList)?.papers.includes(paper.id)) &&
    (!queryInLibrary || title(paper.fields).toLocaleLowerCase().includes(queryInLibrary) || paper.doi?.toLowerCase().includes(queryInLibrary)))
    .sort((a, b) => Number(b.bookmarked) - Number(a.bookmarked));

  const libraryPapers = (papers || []).map(paper => ({ id: paper.id, label: title(paper.fields), screening: paper.screening }));
  const activePapers = libraryPapers.filter(paper => paper.screening !== "excluded");
  const currentPaper = papers?.find(paper => paper.id === reader?.paper);
  const readerPublication = currentPaper?.doi
    ? "https://doi.org/" + currentPaper.doi.split("/").map(encodeURIComponent).join("/")
    : safeLink(currentPaper?.fields.URL);
  const demo = papers?.some(paper => paper.sources.some(source => source.provider === "demo_fixture")) ?? false;
  const currentSection = sections.find(item => item.id === section);

  return <div className="workspace">
    <aside className="workspace-rail">
      <p className="rail-caption">Workspace</p>
      <nav aria-label="Workspace sections">
        {sections.map(item => <button key={item.id} type="button" className="nav-item"
          aria-current={(reader ? item.id === "library" : section === item.id) ? "page" : undefined}
          onClick={() => navigate(item.id)}>
          <Glyph icon={item.icon} /><span>{item.label}</span>
        </button>)}
      </nav>
      <details className="rail-settings"><summary>Project settings</summary>
        <ProjectForm project={project} save={saveProject} />
      </details>
    </aside>
    <div className="workspace-main">
      {message && <p role={message.error ? "alert" : "status"} className="message">{message.text}</p>}
      <div hidden={!!reader || section !== "search"}>
        <header className="project-summary">
          <div className="hero-copy">
            {demo && <span className="demo-label">Synthetic demo</span>}
            <h1>{demo ? project.name.replace(/ \(synthetic demo\)$/, "") : project.name}</h1>
            <p>{project.question}</p>
          </div>
        </header>
        <div className="evidence-dashboard">
          <ProjectResearch project={project.id} lists={lists} demo={demo} paperCount={papers?.length}
            onOpenLibrary={() => navigate("library")} onOpenCitation={citation => openReader(citation.paper, citation)} />
          <aside className="panel library-preview" aria-label="Project papers">
            <div className="section-icon"><Glyph icon="library" /></div>
            <h2>Project papers</h2>
            <p className="muted">{papers ? `${papers.length} saved ${papers.length === 1 ? "paper" : "papers"}` : "Loading library…"}</p>
            {papers?.length ? <ul>
              {papers.slice(0, 3).map(paper => <li key={paper.id}>
                <button type="button" onClick={() => openReader(paper.id)}>
                  <span>{title(paper.fields)}</span><Glyph icon="arrow" />
                </button>
              </li>)}
            </ul> : null}
            {!!papers?.length && <button type="button" className="outline" onClick={() => navigate("library")}>Browse library</button>}
            <details className="quick-guide" lang="fa" dir="rtl">
              <summary>راهنمای فارسی</summary>
              <ol>
                <li>{demo ? <>با <bdi>Try sample search</bdi> شروع کن تا نمونهٔ جست‌وجو را ببینی.</> :
                  <>از <bdi>Paper library</bdi> مقاله‌ای ذخیره کن و PDF آن را اضافه کن.</>}</li>
                <li>برای یافتن متن، کلیدواژه بنویس یا با <bdi>Ask a question</bdi> سؤال کوتاه بپرس.</li>
                <li>روی نتیجه بزن تا متن برجسته را روی صفحهٔ PDF ببینی.</li>
              </ol>
            </details>
          </aside>
        </div>
      </div>
      {!reader && section !== "search" && <div className="section-heading">
        <span className="section-icon">{currentSection && <Glyph icon={currentSection.icon} />}</span>
        <h1>{currentSection?.label}</h1>
      </div>}
      <div className="section-stack" hidden={!!reader || section !== "compare"}>
        <ComparisonWorkspace project={project.id} papers={activePapers} />
      </div>
      <div className="section-stack" hidden={!!reader || section !== "opportunities"}>
        <Opportunities project={project.id} papers={activePapers} />
      </div>
      <div className="section-stack" hidden={!!reader || section !== "notes"}>
        <LiteratureWorkspace project={project.id} papers={activePapers} libraryPapers={libraryPapers} visible={!reader && section === "notes"}
          onOpenCitation={citation => openReader(citation.paper, citation)} />
      </div>
      <div className="grid library-grid" hidden={!!reader || section !== "library"}>
      <section className="panel" aria-busy={busy}>
        <h2>Find and save papers</h2>
        <p className="muted">Search by title or DOI, then save a result to this project.</p>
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
        {results && <ul className="cards">{results.map((item, index) => {
          const saved = papers?.find(paper =>
            (item.doi && paper.doi?.toLowerCase() === item.doi.toLowerCase()) ||
            paper.sources.some(source => source.provider === item.provider && source.provider_id === item.provider_id));
          return <li key={item.provider + item.provider_id + index}>
            <h3>{title(item.fields)}</h3>
            <p className="muted">{item.provider === "crossref" ? "Crossref" : "ACL Anthology manifest"}
              {item.checked_at && " · Checked " + date(item.checked_at)}</p>
            <div className="actions">
              {saved ? <>
                <span className="paper-status">Saved</span>
                <button className="outline" onClick={() => openReader(saved.id)}>Open saved paper</button>
              </> : <>
                <button disabled={busy} onClick={() => saveCandidate(item, true)}>Save and open PDF reader</button>
                <button className="outline" disabled={busy} onClick={() => saveCandidate(item, false)}>Save to library</button>
              </>}
            </div>
          </li>;
        })}</ul>}
        {cursor && <button className="outline" disabled={busy} onClick={() => nextPage(cursor)}>Load more</button>}
      </section>
      <section className="panel library-panel" aria-busy={busy}>
        <h2>Saved papers</h2>
        {!!papers?.length && <label>Filter saved papers<input value={libraryFilter} placeholder="Title or DOI"
          onChange={event => setLibraryFilter(event.target.value)} /></label>}
        <details><summary>Manage reading lists</summary>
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
        </details>
        {lists.length > 0 && <label>Show list<select aria-label="Show list" value={selectedList} onChange={event => setSelectedList(event.target.value)}>
          <option value="">All papers</option>
          {lists.map(list => <option key={list.id} value={list.id}>{list.name}</option>)}
        </select></label>}
        {shown === undefined ? <p role="status">Loading papers…</p> :
          shown.length === 0 ? <div className="search-empty">
            {queryInLibrary ? <><p>No saved papers match this filter.</p><button className="outline" type="button"
              onClick={() => setLibraryFilter("")}>Clear title or DOI filter</button></> :
              <p>{selectedList ? "This list is empty. Choose All papers to see your full library." :
                "Use Find and save papers to add a publication. Then open its PDF reader to attach the file."}</p>}
          </div> :
          <ul className="cards">{shown.map(paper => {
            const status = pdfStatuses?.[paper.id];
            const noPdf = pdfStatuses !== null && !status;
            return <li key={paper.id}>
            <h3>{title(paper.fields)}</h3>
            <p className="muted">{paper.sources.some(source => source.provider === "demo_fixture") ? "Synthetic demo fixture" : "Source metadata"} · {paper.fields.published?.["date-parts"]?.[0]?.[0] ?? "Year unavailable"}</p>
            {(paper.doi || safeLink(paper.fields.URL)) && <a className="paper-link"
              href={paper.doi ? "https://doi.org/" + encodeURI(paper.doi).replace(/[?#]/g, c => encodeURIComponent(c)) :
                safeLink(paper.fields.URL)} target="_blank" rel="noreferrer">Open publication ↗</a>}
            {paper.source_update_events.length > 0 && <p className="message">Source update reported. Inspect the event before using this record.</p>}
            <div className="actions paper-actions">
              <button type="button" onClick={() => openReader(paper.id)}>{noPdf ? "Add PDF" : "Open PDF reader"}</button>
              {status && <span className="paper-status" data-status={status}>{labelsByPdfStatus[status]}</span>}
              {noPdf && <span className="paper-status">No PDF added</span>}
            </div>
            <details><summary>Paper settings</summary>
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
            </details></details>
          </li>;
          })}</ul>}
      </section>
      </div>
      {reader && <section className="reader-workspace">
        <button className="back-button outline" type="button" onClick={closeReader}>
          <Glyph icon="back" /> Back to {currentSection?.label.toLowerCase() || "evidence search"}
        </button>
        <header className="section-heading">
          <span className="section-icon"><Glyph icon="brand" /></span>
          <h1 tabIndex={-1} ref={readerHeading}>{currentPaper ? title(currentPaper.fields) : "PDF reader"}</h1>
        </header>
        <DocumentReader key={reader.paper + (reader.anchor?.passage || "")} project={project.id} paper={reader.paper}
          anchor={reader.anchor} sourceRevision={JSON.stringify(currentPaper?.source_update_events || [])}
          publicationUrl={readerPublication}
          onOpenNotes={() => navigate("notes")}
          onSearch={() => navigate("search")} />
      </section>}
    </div>
  </div>;
}
