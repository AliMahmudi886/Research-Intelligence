from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 150
MAX_PAGE_TEXT = 50_000
MAX_PNG = 4 * 1024 * 1024
MAX_RESULT = 30 * 1024 * 1024
PARSER = "pdfium-5.15.2/line-anchors-v1"
WORK_SECONDS = 120
TERMINAL_ERRORS = {
    "invalid_pdf", "encrypted_pdf", "unsupported_pdf_features", "page_limit",
    "image_size_limit", "render_size_limit", "source_missing",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Span(Strict):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    boxes: list[tuple[Coordinate, Coordinate, Coordinate, Coordinate]] = Field(max_length=8)

    @model_validator(mode="after")
    def verify_region(self):
        if self.end <= self.start or any(x1 <= x0 or y1 <= y0 for x0, y0, x1, y1 in self.boxes):
            raise ValueError("Invalid source region")
        return self


class ParsedPage(Strict):
    number: int = Field(ge=1, le=MAX_PAGES)
    width: int = Field(ge=1, le=1500)
    height: int = Field(ge=1, le=1500)
    quality: Literal["text", "no_text_layer", "text_limited", "no_geometry"]
    text: str = Field(max_length=MAX_PAGE_TEXT)
    spans: list[Span] = Field(max_length=2000)

    @model_validator(mode="after")
    def verify_spans(self):
        previous = 0
        for span in self.spans:
            if span.start < previous or span.end > len(self.text) or not self.text[span.start:span.end].strip():
                raise ValueError("Invalid page offsets")
            previous = span.end
        return self


class ParsedResult(Strict):
    parser: Literal[PARSER]
    pages: list[ParsedPage] = Field(min_length=1, max_length=MAX_PAGES)

    @model_validator(mode="after")
    def verify_page_order(self):
        if [page.number for page in self.pages] != list(range(1, len(self.pages) + 1)):
            raise ValueError("Non-contiguous pages")
        return self


def atomic_bytes(path: Path, payload: bytes):
    staging = path.with_suffix(path.suffix + ".tmp")
    staging.write_bytes(payload)
    staging.replace(path)
