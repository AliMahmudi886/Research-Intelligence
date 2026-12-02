"""Lease parse jobs and validate offline results before exposing any derivatives."""

import hashlib
import logging
import os
import shutil
import stat
import struct
import time
from datetime import timedelta
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import create_engine, or_, select
from sqlalchemy.orm import Session

from .document_models import Document, Page, ParseRun, Passage
from .document_storage import blob_path, image_path
from .models import new_id, utc_now
from .pdf_contract import (
    MAX_PNG, MAX_RESULT, TERMINAL_ERRORS, WORK_SECONDS, ParsedResult, atomic_bytes,
)


log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
LEASE_SECONDS = WORK_SECONDS + 25


def claim(engine):
    with Session(engine) as db, db.begin():
        now = utc_now()
        run = db.scalar(select(ParseRun).where(or_(
            ParseRun.state == "queued",
            (ParseRun.state == "processing") & (ParseRun.lease_until <= now),
        )).order_by(ParseRun.created_at, ParseRun.id).limit(1).with_for_update(skip_locked=True))
        if run is None:
            return None
        expired = run.lease_token
        if run.attempt >= MAX_ATTEMPTS:
            run.state = "failed"
            run.error = "lease_expired"
            run.finished_at = now
            run.lease_token = run.lease_until = None
            return None, None, None, expired
        run.state = "processing"
        run.attempt += 1
        run.lease_token = new_id()
        run.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        run.error = None
        document = db.get(Document, run.document_id)
        return run.id, run.lease_token, (document.id, document.digest), expired


def locked_run(db, run_id, token):
    return db.scalar(select(ParseRun).where(
        ParseRun.id == run_id, ParseRun.lease_token == token,
        ParseRun.state == "processing", ParseRun.lease_until > utc_now(),
    ).with_for_update())


def fail(engine, run_id, token, reason):
    with Session(engine) as db, db.begin():
        run = locked_run(db, run_id, token)
        if run is None:
            return
        terminal = reason in TERMINAL_ERRORS or run.attempt >= MAX_ATTEMPTS
        run.state = "failed" if terminal else "queued"
        run.error = reason
        run.lease_token = run.lease_until = None
        if terminal:
            run.finished_at = utc_now()


def read_small(path, limit):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    if os.open in os.supports_dir_fd:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            descriptor = os.open(path.name, flags, dir_fd=directory)
        finally:
            os.close(directory)
    else:
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Invalid parser artifact")
        descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        details = os.fstat(stream.fileno())
        if not stat.S_ISREG(details.st_mode) or details.st_size > limit:
            raise ValueError("Invalid parser artifact")
        result = stream.read(limit + 1)
    if len(result) > limit:
        raise ValueError("Oversized parser artifact")
    return result


def validated_png(path, width, height):
    payload = read_small(path, MAX_PNG)
    if (len(payload) < 33 or payload[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            or struct.unpack(">II", payload[16:24]) != (width, height)):
        raise ValueError("Unexpected image dimensions")
    return payload


def finish(engine, run_id, token, directory):
    result = ParsedResult.model_validate_json(read_small(directory / "result.json", MAX_RESULT))
    with Session(engine) as db, db.begin():
        run = locked_run(db, run_id, token)
        if run is None:
            return
        if run.parser != result.parser:
            raise ValueError("Unexpected parser version")
        target = image_path(token, 1).parent
        target.mkdir(parents=True, exist_ok=True)
        total_bytes = 0
        for page in result.pages:
            image = validated_png(directory / f"{page.number}.png", page.width, page.height)
            total_bytes += len(image)
            if total_bytes > 160 * 1024 * 1024:
                raise ValueError("Oversized render set")
            atomic_bytes(image_path(token, page.number), image)
            db.add(Page(run_id=run.id, number=page.number, width=page.width, height=page.height,
                        quality=page.quality, text=page.text))
        db.flush()
        for page in result.pages:
            for span in page.spans:
                excerpt = page.text[span.start:span.end]
                db.add(Passage(run_id=run.id, page_number=page.number, start=span.start, end=span.end,
                               excerpt=excerpt, digest=hashlib.sha256(excerpt.encode()).hexdigest(), boxes=span.boxes))
        run.artifact_key = token
        run.state = "ready" if all(page.quality == "text" for page in result.pages) else "partial"
        run.finished_at = utc_now()
        run.lease_token = run.lease_until = None


def process(engine, spool, task):
    run_id, token, document, expired = task
    if expired:
        shutil.rmtree(spool / expired, ignore_errors=True)
        shutil.rmtree(image_path(expired, 1).parent, ignore_errors=True)
    if run_id is None:
        return

    directory = spool / token
    directory.mkdir()
    try:
        try:
            digest = hashlib.sha256()
            with blob_path(document[0]).open("rb") as source, (directory / "source.pdf").open("xb") as target:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
                    target.write(block)
        except FileNotFoundError:
            fail(engine, run_id, token, "source_missing")
            return
        if digest.hexdigest() != document[1]:
            fail(engine, run_id, token, "source_missing")
            return
        atomic_bytes(directory / "request", b"")
        deadline = time.monotonic() + WORK_SECONDS + 8
        while time.monotonic() < deadline:
            if (directory / "error").is_file():
                reason = read_small(directory / "error", 60).decode("ascii")
                accepted = TERMINAL_ERRORS | {"parser_timeout", "parser_failed"}
                fail(engine, run_id, token, reason if reason in accepted else "parser_failed")
                return
            if (directory / "result.json").is_file():
                finish(engine, run_id, token, directory)
                return
            time.sleep(0.3)
        fail(engine, run_id, token, "parser_timeout")
    except (OSError, ValueError, ValidationError):
        shutil.rmtree(image_path(token, 1).parent, ignore_errors=True)
        fail(engine, run_id, token, "parser_failed")
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    spool = Path(os.environ["RESEARCH_SPOOL"]).resolve()
    spool.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            task = claim(engine)
            if task:
                process(engine, spool, task)
            else:
                time.sleep(1)
        except Exception:
            log.error("Document worker loop failed; the database lease will recover unfinished work.")
            time.sleep(2)


if __name__ == "__main__":
    main()
