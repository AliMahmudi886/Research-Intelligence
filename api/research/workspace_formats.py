import re
from urllib.parse import quote, urlencode

from .search_api import publication_year
from .sources import source_link

EXPORT_PROFILE = "markdown-reference-only-v1"
BIBLIOGRAPHIC_RIGHTS = {"metadata_and_link_only"}


def clean(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def first_text(values):
    return next((clean(value) for value in values if clean(value)), "") if isinstance(values, list) else ""


def bibliography(paper, fields):
    author_names = []
    raw = fields.get("author")
    for author in raw if isinstance(raw, list) else []:
        if isinstance(author, dict):
            given, family = clean(author.get("given")), clean(author.get("family"))
            if given or family:
                author_names.append((family, given))
    return {
        "key": "paper" + paper.id.replace("-", ""),
        "title": first_text(fields.get("title")) or paper.doi or "Untitled publication",
        "year": publication_year(fields), "doi": paper.doi, "url": source_link(fields.get("URL")),
        "venue": first_text(fields.get("container-title")), "authors": author_names, "kind": paper.kind,
    }


def doi_link(doi):
    return "https://doi.org/" + quote(doi, safe="/") if doi else None


_TEX = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "&": r"\&", "%": r"\%",
    "$": r"\$", "#": r"\#", "_": r"\_", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"
}


def tex(value):
    return "".join(_TEX.get(part, part) for part in clean(value))


def bibtex(records):
    entries = []
    for record in records:
        entry_type = {"journal-article": "article", "proceedings-article": "inproceedings"}.get(record["kind"], "misc")
        venue_type = {"article": "journal", "inproceedings": "booktitle"}.get(entry_type, "howpublished")
        fields = {"title": "{" + tex(record["title"]) + "}"}
        authors = ["{"+tex(family)+"}, {"+tex(given)+"}" if family and given else "{"+tex(family or given)+"}"
                   for family, given in record["authors"]]
        if authors:
            fields["author"] = " and ".join(authors)
        if record["year"]:
            fields["year"] = str(record["year"])
        if record["venue"]:
            fields[venue_type] = tex(record["venue"])
        if record["doi"]:
            fields["doi"] = tex(record["doi"])
        url = doi_link(record["doi"]) or record["url"]
        if url:
            fields["url"] = tex(url)
        body = ",\n".join(f"  {field} = {{{value}}}" for field, value in fields.items())
        entries.append(f"@{entry_type}{{{record['key']},\n{body}\n}}")
    return "\n\n".join(entries) + ("\n" if entries else "")


def markdown_text(value):
    return re.sub(r"[!#()*+.<>\[\]_`{}|~&>\\-]", lambda match: "\\" + match.group(0), value)


def passage_url(project_id, origin, item):
    params = urlencode({"project": project_id, "paper": item["paper_id"], "document": item["document_id"],
                        "run": item["run_id"], "passage": item["passage_id"]})
    return f"{origin}/?{params}"


def pdf_notes_markdown(notes, project_id, origin):
    chunks = ["# PDF notes"]
    for note in notes:
        filename = markdown_text(clean(note["filename"]))
        link = passage_url(project_id, origin, note)
        body = "\n".join(markdown_text(line.lstrip()) for line in note["body"].splitlines())
        chunks.extend([f"## {filename} · page {note['page_number']}", body, f"[Open highlight](<{link}>)"])
    return "\n\n".join(chunks) + "\n"


def markdown(content, citations, project_id, origin):
    title = markdown_text(clean(content["title"]))
    paragraphs = [markdown_text(line.lstrip()) for line in content["body"].splitlines()]
    chunks = [f"# {title}", "\n".join(paragraphs)]
    if citations:
        lines = []
        for number, item in enumerate(citations, 1):
            record = item["bibliography"]
            label = markdown_text(record["title"])
            target = doi_link(record["doi"]) or record["url"]
            if target:
                target = quote(target, safe=":/?#[]@!$&'*+,;=%-._~")
                label = f"[{label}](<{target}>)"
            year = f" ({record['year']})" if record["year"] else ""
            location = ""
            if item.get("passage_id"):
                location = f", page {item['page']} · [Local passage](<{passage_url(project_id, origin, item)}>)"
            lines.append(f"{number}. {label}{year}{location}")
        chunks.extend(["## Sources", "\n".join(lines)])
    return "\n\n".join(chunks) + "\n"
