import re
from collections import defaultdict, deque

from .comparison import public_paper, reviewed_anchors, snapshot_key
from .evidence import fingerprint
from .sources import SourceError, normalize_doi

MAX_PAPERS = 30
MAX_EDGES = 160
MAX_DEPTH = 2
VIEWS = {
    "citations": {"CITES"},
    "people": {"HAS_AUTHOR", "HAS_AFFILIATION"},
    "topics": {"STUDIES_TOPIC"},
    "methods": {"USES_METHOD", "USES_DATASET", "EVALUATES_WITH", "REPORTS_RESULT"},
    "disputes": {"CANDIDATE_DISAGREEMENT", "CONTRADICTS"},
}


def doi_key(value):
    if not isinstance(value, str):
        return None
    try:
        return normalize_doi(value)
    except SourceError:
        return None


def scalar_label(value):
    return value.strip()[:500] if isinstance(value, str) and value.strip() else None


def metadata_source(paper, key):
    provenance = paper["metadata_sources"].get(key)
    if not provenance:
        return None
    row = paper["observations"].get((provenance["provider"], provenance["provider_id"]))
    if not row:
        return None
    return {"kind": "metadata", "paper_id": paper["id"], "provider": row.provider, "observation_id": row.id,
            "provider_id": row.provider_id, "digest": row.digest, "field": key, "checked_at": row.checked_at}


def citation_neighborhood(edges, root, depth):
    adjacent = defaultdict(list)
    for edge in edges:
        if edge["type"] == "CITES":
            adjacent[edge["source"]].append(edge["target"])
    visited = {root: 0}
    queue = deque([root])
    while queue:
        node = queue.popleft()
        if visited[node] >= depth:
            continue
        for target in adjacent[node]:
            if target not in visited:
                visited[target] = visited[node] + 1
                queue.append(target)
    return visited


def build_graph(papers, reviews, view, root, depth):
    nodes = {
        row["id"]: {"id": row["id"], "kind": "paper", **public_paper(row),
                    "label": row["title"] or row["doi"] or "Untitled publication"}
        for row in papers.values()
    }
    edges = {}
    keyed_dois = defaultdict(list)
    for row in papers.values():
        if row["doi"]:
            keyed_dois[doi_key(row["doi"])].append(row["id"])

    def node(kind, label, identity=None):
        identifier = kind + ":" + fingerprint(identity or label.casefold())[:32]
        nodes.setdefault(identifier, {"id": identifier, "kind": kind, "label": label})
        return identifier

    def edge(kind, first, second, source, status, **details):
        key = kind, first, second
        if key not in edges and first != second:
            edges[key] = {"id": fingerprint(key)[:32], "type": kind, "source": first, "target": second,
                          "status": status, "provenance": source, **details}

    for publication_id, paper in papers.items():
        metadata = paper["metadata"]
        for key in ("reference", "subject", "author"):
            provenance = metadata_source(paper, key)
            values = metadata.get(key)
            if not provenance or not isinstance(values, list):
                continue
            for value in values[:100]:
                if key == "reference" and isinstance(value, dict):
                    doi = doi_key(value.get("DOI"))
                    matches = keyed_dois.get(doi, []) if doi else []
                    if len(matches) == 1:
                        edge("CITES", publication_id, matches[0],
                             [{**provenance, "reference_doi": value["DOI"]}], "reported_metadata")
                elif key == "subject":
                    label = scalar_label(value)
                    if label:
                        edge("STUDIES_TOPIC", publication_id, node("topic", label), [provenance], "reported_metadata")
                elif key == "author" and isinstance(value, dict):
                    name = " ".join(filter(None, (scalar_label(value.get("given")), scalar_label(value.get("family")))))
                    orcid = scalar_label(value.get("ORCID"))
                    if orcid and not re.fullmatch(r"https?://orcid\.org/\d{4}-\d{4}-\d{4}-\d{3}[\dX]", orcid, re.I):
                        orcid = None
                    if name:
                        identity = orcid.rsplit("/", 1)[-1].upper() if orcid else [publication_id, name]
                        author_id = node("author", name, identity)
                        edge("HAS_AUTHOR", publication_id, author_id, [provenance], "reported_metadata")
                    affiliations = value.get("affiliation")
                    if isinstance(affiliations, list):
                        for affiliation in affiliations[:12]:
                            if not isinstance(affiliation, dict):
                                continue
                            label = scalar_label(affiliation.get("name"))
                            if label:
                                institution = node("institution", label, [publication_id, label])
                                edge("HAS_AFFILIATION", publication_id, institution, [provenance], "reported_metadata")
        for field, relationship in (("method", "USES_METHOD"), ("dataset", "USES_DATASET"),
                                    ("metric_result", "REPORTS_RESULT")):
            value = paper["fields"].get(field)
            if not value or value["state"] != "accepted" or value["attribution"] != "author_reported":
                continue
            sources = [{"kind": "passage", "review_id": value["review_id"], **item} for item in value["evidence"]]
            target = node("finding", value["value"], [publication_id, value["review_id"]]) if field == "metric_result" else node(field, value["value"])
            edge(relationship, publication_id, target, sources, "reviewed")
            if field == "metric_result" and value["metric"]:
                metric = value["metric"]
                metric_node = node("metric", metric["label"] + " (" + metric["unit"] + ")",
                                   [metric["label"].casefold(), metric["unit"]])
                edge("EVALUATES_WITH", publication_id, metric_node, sources, "reviewed")

    for review in reviews:
        first, second = papers[review.left_id], papers[review.right_id]
        if review.snapshot != snapshot_key((first, second)):
            continue
        dispute = review.decision.get("disagreement")
        if not dispute or dispute["state"] == "rejected":
            continue
        first_anchor = reviewed_anchors(first).get(dispute["left_passage"])
        second_anchor = reviewed_anchors(second).get(dispute["right_passage"])
        if first_anchor and second_anchor:
            kind = "CONTRADICTS" if dispute["state"] == "confirmed" else "CANDIDATE_DISAGREEMENT"
            source = [{"kind": "passage", "comparison_review_id": review.id, **item}
                      for item in (first_anchor, second_anchor)]
            edge(kind, review.left_id, review.right_id, source, dispute["state"],
                 proposition=dispute["proposition"], reasoning=dispute["reasoning"])

    ranked = sorted(edges.values(), key=lambda row: (row["type"], row["source"], row["target"]))
    keep_types = VIEWS.get(view)
    chosen = [edge for edge in ranked if keep_types is None or edge["type"] in keep_types]
    focus = None
    if root:
        focus = citation_neighborhood(ranked, root, depth) if view in {"all", "citations"} else {root: 0}
        chosen = [edge for edge in chosen if edge["source"] in focus or
                  (edge["type"] != "CITES" and edge["target"] in focus)]
        if view in {"all", "citations"}:
            chosen = [edge for edge in chosen if edge["type"] != "CITES" or
                      (edge["source"] in focus and edge["target"] in focus and focus[edge["source"]] < depth)]
    visible = {key for edge in chosen[:MAX_EDGES] for key in (edge["source"], edge["target"])}
    visible.update(focus if focus is not None else papers)
    chronology = sorted([nodes[key] for key in papers], key=lambda row: (
        row["year"] is None, row["year"] or 0, row["label"], row["id"],
    ))
    return {"nodes": [nodes[key] for key in sorted(visible)], "edges": chosen[:MAX_EDGES],
            "omitted_edges": max(0, len(chosen) - MAX_EDGES), "chronology": chronology,
            "citation_distances": focus if view in {"all", "citations"} else None}
