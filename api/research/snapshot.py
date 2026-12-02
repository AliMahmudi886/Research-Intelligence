"""Offline document snapshot and integrity checks for the local Compose profile."""

import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from .document_models import Document, Page, ParseRun, Passage
from .document_storage import blob_path, data_root, image_path
from .pdf_contract import MAX_BYTES, MAX_PNG
from .evidence import verify_anchor


UUID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
ORIGINAL = re.compile(rf"originals/{UUID}\.pdf")
RENDER = re.compile(rf"renders/{UUID}/[1-9][0-9]{{0,2}}\.png")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory():
    engine = create_engine(os.environ["DATABASE_URL"])
    root = data_root()
    files, sizes, passages = {}, {}, 0

    def track(path, limit, expected=None, size=None):
        relative = path.relative_to(root).as_posix()
        if not (ORIGINAL.fullmatch(relative) or RENDER.fullmatch(relative)):
            raise ValueError("Invalid storage key")
        if path.is_symlink() or path.parent.is_symlink() or path.parent.parent.is_symlink():
            raise ValueError(f"Unexpected symlink in {relative}")
        actual_size = path.stat().st_size
        if not path.is_file() or not 0 < actual_size <= limit or (size is not None and actual_size != size):
            raise ValueError(f"Invalid file size or type in {relative}")
        actual = digest(path)
        if expected is not None and actual != expected:
            raise ValueError(f"Digest mismatch in {relative}")
        files[relative] = actual
        sizes[relative] = actual_size

    with Session(engine) as db:
        documents = 0
        for document in db.scalars(select(Document).execution_options(yield_per=100)):
            track(blob_path(document.id), MAX_BYTES, document.digest, document.byte_count)
            documents += 1
        pages = 0
        for number, key in db.execute(select(Page.number, ParseRun.artifact_key).join(
                ParseRun, Page.run_id == ParseRun.id).execution_options(yield_per=100)):
            if not key:
                raise ValueError("A persisted page has no render key")
            track(image_path(key, number), MAX_PNG)
            pages += 1
        for passage, page in db.execute(select(Passage, Page).join(
                Page, (Passage.run_id == Page.run_id) & (Passage.page_number == Page.number)
        ).execution_options(yield_per=100)):
            if not verify_anchor(passage, page):
                raise ValueError(f"Passage integrity failure for {passage.id}")
            passages += 1
    return {"documents": documents, "pages": pages, "passages": passages, "files": files, "sizes": sizes}


def export_storage():
    result = inventory()
    print("SNAPSHOT_INVENTORY " + json.dumps(result, sort_keys=True), file=sys.stderr, flush=True)
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for relative in sorted(result["files"]):
            filename = data_root() / relative
            entry = tarfile.TarInfo(relative)
            entry.size = result["sizes"][relative]
            with filename.open("rb") as stream:
                archive.addfile(entry, stream)


def import_storage():
    root = data_root()
    if any(root.iterdir()):
        raise ValueError("Restore requires an empty document volume")
    seen = set()
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
        for entry in archive:
            original = ORIGINAL.fullmatch(entry.name)
            render = RENDER.fullmatch(entry.name)
            if (not (original or render) or not entry.isreg() or entry.name in seen
                    or not 0 < entry.size <= (MAX_BYTES if original else MAX_PNG)):
                raise ValueError("Unexpected archive member")
            seen.add(entry.name)
            target = root.joinpath(*entry.name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(entry) as source, target.open("xb") as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
    result = inventory()
    if seen != set(result["files"]):
        raise ValueError("Archive file set does not match the restored database")
    print(json.dumps(result, sort_keys=True))


def main():
    command = sys.argv[1]
    if command == "export":
        export_storage()
    elif command == "import":
        import_storage()
    else:
        raise ValueError("Unknown snapshot operation")


if __name__ == "__main__":
    main()
