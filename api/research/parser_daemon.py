"""Offline service consuming one quarantined PDF at a time."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

from .pdf_contract import WORK_SECONDS, atomic_bytes


def process(job):
    try:
        result = subprocess.run(
            [sys.executable, "-m", "research.pdf_parser", str(job)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=False, timeout=WORK_SECONDS,
        )
        if result.returncode or not any((job / name).is_file() for name in ("error", "result.json")):
            atomic_bytes(job / "error", b"parser_failed")
    except subprocess.TimeoutExpired:
        atomic_bytes(job / "error", b"parser_timeout")


def main():
    spool = Path(os.environ["RESEARCH_SPOOL"]).resolve()
    spool.mkdir(parents=True, exist_ok=True)
    # A previous daemon may have died after taking a claim. This service is a singleton,
    # and retrying an unfinished nonce remains safe while its database lease is valid.
    for directory in spool.iterdir():
        if re.fullmatch(r"[a-f0-9-]{36}", directory.name) and directory.is_dir():
            running = directory / "running"
            if running.is_file() and not any((directory / f).exists() for f in ("result.json", "error")):
                running.rename(directory / "request")

    while True:
        jobs = sorted(spool.glob("*/request"), key=lambda entry: entry.parent.name)
        for marker in jobs:
            job = marker.parent
            if re.fullmatch(r"[a-f0-9-]{36}", job.name) is None:
                continue
            try:
                marker.rename(job / "running")
                process(job)
            except FileNotFoundError:
                # The coordinator already invalidated and removed the leased attempt.
                continue
        time.sleep(0.25)


if __name__ == "__main__":
    main()
