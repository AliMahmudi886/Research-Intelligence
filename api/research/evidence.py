"""Bounded extractive proposals and validation against immutable PDF anchors."""

import hashlib
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


SCHEMA = "research-fields-v1"
ENGINE = "explicit-labels-en-v1"
MAX_INPUT = 5000
FieldName = Literal["objective", "method", "dataset", "sample_size", "protocol", "baseline", "metric_result", "limitation"]
FIELDS = {
    "objective": ("objective", "research question", "aim"),
    "method": ("method", "methodology", "approach"),
    "dataset": ("dataset", "benchmark corpus", "data"),
    "sample_size": ("sample size",),
    "protocol": ("evaluation protocol", "protocol", "test split"),
    "baseline": ("baseline", "baselines"),
    "metric_result": ("result", "results", "score"),
    "limitation": ("limitation", "limitations"),
}
PATTERNS = {
    key: re.compile(r"^(?:" + "|".join(re.escape(label) for label in labels) + r")\s*[:：]\s*(\S.*)$", re.I)
    for key, labels in FIELDS.items()
}
NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
NUMBER_TOKEN = re.compile(r"(?<![\w.+-])" + NUMBER + r"(?![\w.])")
NUMBER_END = r"(?![\w.]|,\d)"
QUALIFIERS = re.compile(r"\b(?:did not|does not|not significant|no evidence|failed to)\b", re.I)
CITATION_CUE = re.compile(r"\baccording to\b", re.I)


def fingerprint(data):
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def source_snapshot(events):
    entries = {}
    severe = False
    for event in events:
        item = {"provider": event["provider"], "event": event["event"]}
        entries[fingerprint(item)] = item
        raw = event["event"]
        if not isinstance(raw, dict):
            continue
        nested = raw.get("update-to")
        candidates = [raw] + (nested if isinstance(nested, list) else [])
        severe |= any(
            str(row.get("type", "")).lower() in {"retraction", "withdrawal", "withdrawn", "removal"}
            for row in candidates if isinstance(row, dict)
        )
    return fingerprint(sorted(entries)), len(entries), severe


def anchor(passage):
    return {"id": passage.id, "page": passage.page_number, "sha256": passage.digest, "excerpt": passage.excerpt}


def verify_anchor(passage, page):
    excerpt = passage.excerpt
    return (
        0 <= passage.start < passage.end <= len(page.text)
        and page.text[passage.start:passage.end] == excerpt
        and hashlib.sha256(excerpt.encode()).hexdigest() == passage.digest
    )


def table_or_qualifier(excerpt):
    return bool(re.search(
        r"\||\b(?:table|figure)\s+\d|\b(?:prior work|according to|previously|did not|not significant)\b|\[\d+\]",
        excerpt, re.I,
    ))


def extract_proposals(passages, incomplete):
    candidates = {name: {} for name in FIELDS}
    for passage in passages:
        excerpt = passage.excerpt.strip()
        for field, matcher in PATTERNS.items():
            match = matcher.fullmatch(excerpt)
            if match:
                value = match[1]
                options = candidates[field]
                if value not in options and len(options) < 3:
                    options[value] = anchor(passage)
                break
    proposals = {}
    for field, options in candidates.items():
        state = "unavailable" if incomplete and not options else "unassessed"
        if options:
            state = "needs_review"
            ambiguous = len(options) > 1 or any(table_or_qualifier(value) for value in options)
            if field == "metric_result":
                ambiguous |= any(len(NUMBER_TOKEN.findall(value)) != 1 for value in options)
            if ambiguous:
                state = "ambiguous"
        proposals[field] = {
            "state": state,
            "candidates": [{"value": value, "evidence": entry} for value, entry in options.items()],
        }
    return proposals


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
PassageId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")]


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    number: Annotated[str, StringConstraints(pattern="^" + NUMBER + "$", max_length=24)]
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    outcome: Literal["accepted", "not_reported", "unavailable", "ambiguous", "rejected"]
    value: ShortText | None = None
    attribution: Literal["author_reported", "cited_work"] | None = None
    attributed_to: ShortText | None = None
    metric: Metric | None = None
    passage_ids: list[PassageId] = Field(default_factory=list, max_length=5)
    reason: Reason
    acknowledge_source_update: bool = False

    @model_validator(mode="after")
    def check_review(self):
        if len(set(self.passage_ids)) != len(self.passage_ids):
            raise ValueError("Duplicate evidence")
        if self.outcome == "accepted":
            if not (self.value and self.attribution and self.passage_ids):
                raise ValueError("Accepted fields need a value, attribution and evidence")
            if (self.attribution == "cited_work") != bool(self.attributed_to):
                raise ValueError("Cited findings need explicit attribution")
        elif any(value is not None for value in (self.value, self.attribution, self.attributed_to, self.metric)):
            raise ValueError("Only accepted fields carry scientific values")
        return self


def validate_review(field, data, passages, scope):
    if data.outcome == "not_reported" and not scope["complete"]:
        return "inspected_scope_incomplete"
    if data.outcome != "accepted":
        return None
    excerpts = [p.excerpt for p in passages]
    supporting = [excerpt for excerpt in excerpts if data.value in excerpt]
    if not supporting:
        return "unsupported_value"
    if all(any(match.group(0) not in data.value for match in QUALIFIERS.finditer(excerpt)) for excerpt in supporting):
        return "qualifier_omitted"
    if data.attribution == "author_reported" and all(CITATION_CUE.search(excerpt) for excerpt in supporting):
        return "cited_work_attribution_required"
    if data.attributed_to and not any(data.attributed_to in excerpt for excerpt in excerpts):
        return "unsupported_attribution"
    if (field == "metric_result") != (data.metric is not None):
        return "explicit_metric_required" if field == "metric_result" else "unexpected_metric"
    if data.metric:
        metric = data.metric
        pattern = r"(?<![\w.+-])" + re.escape(metric.number) + NUMBER_END + r"\s*" + re.escape(metric.unit) + r"(?![\w%])"
        has_label = re.search(r"(?<!\w)" + re.escape(metric.label) + r"(?!\w)", data.value, re.I)
        # Bind the number and unit in the same quoted text. Cross-cell and
        # unitless results remain unresolved in this first profile.
        if not has_label or not re.search(pattern, data.value):
            return "metric_not_bound"
        if table_or_qualifier(data.value) or any(
            data.value in excerpt and ("|" in excerpt or re.search(r"\btable\s+\d", excerpt, re.I))
            for excerpt in excerpts
        ) or len(NUMBER_TOKEN.findall(re.sub(re.escape(metric.label), "", data.value, count=1, flags=re.I))) != 1:
            return "metric_context_ambiguous"
    return None
