"""Single-job PDFium entry point. Run only inside the parser service."""

import ctypes
import io
import json
import math
import sys
import unicodedata
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from .pdf_contract import (
    MAX_PAGE_TEXT, MAX_PAGES, MAX_PNG, MAX_RESULT, PARSER, atomic_bytes,
)


class Rejected(Exception):
    pass


def normalized_box(converter, box, width, height):
    left, bottom, right, top = box
    if not all(math.isfinite(value) for value in box):
        return None
    positions = [converter.to_bitmap(x, y) for x in (left, right) for y in (bottom, top)]
    x_values, y_values = zip(*positions)
    x0, x1 = (max(0, min(width, value)) / width for value in (min(x_values), max(x_values)))
    y0, y1 = (max(0, min(height, value)) / height for value in (min(y_values), max(y_values)))
    if x0 < x1 and y0 < y1:
        return [round(value, 6) for value in (x0, y0, x1, y1)]
    return None


def extract_lines(text_page, converter, width, height):
    count = text_page.count_chars()
    if count <= 0:
        return "", [], "no_text_layer"
    if count > MAX_PAGE_TEXT:
        return "", [], "text_limited"

    parts, spans, characters, region = [], [], [], []
    offset = 0
    previous_right = None
    invalid_character = False

    def append_line():
        nonlocal offset, previous_right
        line = "".join(characters).strip()
        if line:
            bounds = []
            if region:
                bounds = [[min(b[0] for b in region), min(b[1] for b in region),
                           max(b[2] for b in region), max(b[3] for b in region)]]
            parts.append(line)
            spans.append({"start": offset, "end": offset + len(line), "boxes": bounds})
            offset += len(line) + 1
        characters.clear()
        region.clear()
        previous_right = None

    for index in range(count):
        codepoint = raw.FPDFText_GetUnicode(text_page.raw, index)
        if codepoint == 0 or codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
            invalid_character = True
            continue
        character = chr(codepoint)
        if character in "\r\n":
            append_line()
            continue
        if character.isspace():
            characters.append(" ")
            continue
        if unicodedata.category(character) in {"Cc", "Cf", "Cs"}:
            invalid_character = True
            continue

        try:
            native = text_page.get_charbox(index)
            box = normalized_box(converter, native, width, height)
        except (pdfium.PdfiumError, ValueError, OverflowError, ctypes.ArgumentError):
            box = None
        if box:
            if previous_right is not None and native[0] - previous_right > 40:
                append_line()
            previous_right = native[2]
            region.append(box)
        characters.append(character)
        if len(characters) >= 500:
            append_line()
    append_line()

    if not parts:
        return "", [], "no_text_layer"
    if len(spans) > 2000:
        return "", [], "text_limited"
    if invalid_character:
        quality = "text_limited"
    else:
        quality = "text" if all(span["boxes"] for span in spans) else "no_geometry"
    return "\n".join(parts), spans, quality


def parse(input_path: Path, output: Path):
    try:
        document = pdfium.PdfDocument(input_path)
    except pdfium.PdfiumError as exc:
        # PdfiumError preserves PDFium's error code when document open fails.
        failure = "encrypted_pdf" if getattr(exc, "err_code", None) == raw.FPDF_ERR_PASSWORD else "invalid_pdf"
        raise Rejected(failure) from exc

    pages = []
    total_png_bytes = 0
    try:
        if raw.FPDF_GetSecurityHandlerRevision(document.raw) >= 0:
            raise Rejected("encrypted_pdf")
        if raw.FPDFDoc_GetAttachmentCount(document.raw) or raw.FPDFDoc_GetJavaScriptActionCount(document.raw):
            raise Rejected("unsupported_pdf_features")
        if not len(document):
            raise Rejected("invalid_pdf")
        if len(document) > MAX_PAGES:
            raise Rejected("page_limit")
        for index in range(len(document)):
            page = document[index]
            try:
                width, height = page.get_size()
                if not all(math.isfinite(n) and 1 <= n <= 14_400 for n in (width, height)):
                    raise Rejected("image_size_limit")
                scale = min(2, 1450 / max(width, height))
                bitmap = page.render(scale=scale, may_draw_forms=False, draw_annots=False)
                try:
                    text_page = page.get_textpage()
                    try:
                        text, spans, quality = extract_lines(
                            text_page, bitmap.get_posconv(page), bitmap.width, bitmap.height,
                        )
                    finally:
                        text_page.close()

                    buffer = io.BytesIO()
                    bitmap.to_pil().save(buffer, format="PNG")
                    size = buffer.getbuffer().nbytes
                    total_png_bytes += size
                    if size > MAX_PNG or total_png_bytes > 160 * 1024 * 1024:
                        raise Rejected("render_size_limit")
                    atomic_bytes(output / f"{index + 1}.png", buffer.getvalue())
                    pages.append({"number": index + 1, "width": bitmap.width, "height": bitmap.height,
                                  "quality": quality, "text": text, "spans": spans})
                finally:
                    bitmap.close()
            finally:
                page.close()
    except pdfium.PdfiumError as exc:
        raise Rejected("invalid_pdf") from exc
    finally:
        document.close()
    payload = json.dumps({"parser": PARSER, "pages": pages}, ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_RESULT:
        raise Rejected("render_size_limit")
    atomic_bytes(output / "result.json", payload)


def main():
    job = Path(sys.argv[1])
    try:
        parse(job / "source.pdf", job)
    except Rejected as exc:
        atomic_bytes(job / "error", str(exc).encode("ascii"))


if __name__ == "__main__":
    main()
