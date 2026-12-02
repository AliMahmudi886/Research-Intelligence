import hashlib
import json
import re
import threading
import time
from urllib.parse import quote, unquote, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict

from .models import utc_now


class SourceError(Exception):
    def __init__(self, code: str, retry_after: int | None = None):
        self.code = code
        self.retry_after = retry_after


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    provider_id: str
    doi: str | None
    kind: str
    fields: dict

    def digest(self):
        payload = json.dumps(self.fields, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()


def normalize_doi(value: str):
    if not isinstance(value, str):
        raise SourceError("invalid_doi")
    doi = unquote(value.strip())
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", doi, flags=re.IGNORECASE)
    if len(doi) > 512 or not re.fullmatch(r"10\.\d{4,9}/[^\s\x00-\x1f]+", doi):
        raise SourceError("invalid_doi")
    return doi.lower()


def source_link(value):
    if isinstance(value, str):
        try:
            parts = urlsplit(value)
            if parts.scheme in {"http", "https"} and parts.hostname and not parts.username and not parts.password:
                return value
        except ValueError:
            pass
    return None


def crossref_metadata(raw):
    paths = ("DOI", "title", "author", "published", "container-title", "type", "relation", "update-to", "license", "URL")
    fields = {path: raw[path] for path in paths if path in raw}
    references = raw.get("reference")
    if isinstance(references, list):
        fields["reference"] = [{"DOI": row["DOI"]} for row in references[:300]
                               if isinstance(row, dict) and isinstance(row.get("DOI"), str) and len(row["DOI"]) <= 512][:100]
    topics = raw.get("subject")
    if isinstance(topics, list):
        fields["subject"] = [item[:500] for item in topics[:50] if isinstance(item, str)]
    return fields


def normalize_crossref(raw):
    doi = normalize_doi(raw["DOI"])
    types = ("journal-article", "proceedings-article", "posted-content", "book-chapter", "report")
    kind = raw.get("type") if raw.get("type") in types else "other"
    fields = crossref_metadata(raw)
    # Abstracts and document bytes have independent rights and are excluded from this metadata cache.
    fields["URL"] = source_link(raw.get("URL"))
    return Record(provider="crossref", provider_id=doi, doi=doi, kind=kind, fields=fields)


class Crossref:
    base = "https://api.crossref.org/works"

    def __init__(self, client=None, ttl=86400):
        self.client = client or httpx.Client(timeout=12, headers={"User-Agent": "ResearchIntelligence/0.1 (local scholarly discovery)"})
        self.ttl = ttl
        self.lock = threading.Lock()
        self.next_request = 0.0
        self.cache = {}

    def request(self, suffix="", **params):
        key = suffix, tuple(sorted(params.items()))
        with self.lock:
            now = time.monotonic()
            cached = self.cache.get(key)
            if cached and now < cached[0]:
                if isinstance(cached[1], SourceError):
                    raise cached[1]
                return cached[1]
            if now < self.next_request:
                raise SourceError("throttled", max(1, int(self.next_request - now + 0.99)))
            self.next_request = now + 1
            try:
                response = self.client.get(self.base + suffix, params=params)
            except httpx.TimeoutException as exc:
                raise SourceError("timeout") from exc
            except httpx.RequestError as exc:
                raise SourceError("unavailable") from exc
            if response.status_code == 404:
                error = SourceError("missing")
                self.store(key, now + 3600, error)
                raise error
            if response.status_code == 429:
                retry = response.headers.get("Retry-After", "")
                delay = min(3600, max(1, int(retry))) if retry.isdecimal() and len(retry) <= 8 else 15
                self.next_request = time.monotonic() + delay
                raise SourceError("throttled", delay)
            if response.status_code in {401, 403}:
                raise SourceError("forbidden")
            if response.status_code >= 500:
                raise SourceError("unavailable")
            if response.is_error:
                raise SourceError("invalid_query")
            try:
                message = response.json()["message"]
                if not isinstance(message, dict):
                    raise ValueError("Unexpected response shape")
            except (TypeError, KeyError, ValueError) as exc:
                raise SourceError("malformed") from exc
            result = message, utc_now()
            cursor_ttl = 180 if "cursor" in params else self.ttl
            # Keep cached response bodies to the metadata fields this adapter uses.
            if isinstance(message.get("items"), list):
                message = {"items": [
                    crossref_metadata(item) if isinstance(item, dict) else item for item in message["items"]
                ], "next-cursor": message.get("next-cursor")}
            elif "DOI" in message:
                message = crossref_metadata(message)
            result = message, result[1]
            self.store(key, now + cursor_ttl, result)
            return result

    def store(self, key, expires, value):
        if len(self.cache) >= 128:
            self.cache.pop(next(iter(self.cache)))
        self.cache[key] = expires, value

    def lookup(self, doi, refresh=False):
        normalized = normalize_doi(doi)
        suffix = "/" + quote(normalized, safe="/")
        if refresh:
            with self.lock:
                self.cache.pop((suffix, ()), None)
        message, checked = self.request(suffix)
        try:
            return normalize_crossref(message), checked
        except (KeyError, TypeError, SourceError) as exc:
            raise SourceError("malformed") from exc

    def updates(self, doi):
        if "," in doi:
            raise SourceError("invalid_query")
        # A refresh intentionally follows its singleton lookup with one list call.
        # Pace the two calls in the same time window as all other requests.
        with self.lock:
            delay = self.next_request - time.monotonic()
        if 0 < delay <= 1:
            time.sleep(delay)
        message, checked = self.request(filter="updates:" + doi, rows=8)
        rows = message.get("items")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise SourceError("malformed")
        fields = {"updates": rows, "truncated": len(rows) == 8}
        return Record(provider="crossref_updates", provider_id=doi, doi=doi, kind="other", fields=fields), checked

    def search(self, query, cursor="*"):
        message, checked = self.request(**{"query.bibliographic": query, "rows": 8, "cursor": cursor})
        rows = message.get("items")
        if not isinstance(rows, list):
            raise SourceError("malformed")
        records = []
        partial = False
        for row in rows:
            try:
                records.append(normalize_crossref(row))
            except (KeyError, TypeError, SourceError):
                partial = True
        next_cursor = message.get("next-cursor")
        return records, next_cursor if len(rows) == 8 and isinstance(next_cursor, str) else None, checked, partial


def load_manifest(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        Record(provider="acl_manifest", provider_id=row["id"], doi=normalize_doi(row["DOI"]),
               kind=row.get("type", "proceedings-article"),
               fields={k: v for k, v in row.items() if k != "id"})
        for row in data["records"]
    ]
