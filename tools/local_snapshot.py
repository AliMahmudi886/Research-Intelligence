"""Back up a stopped local Compose workspace or restore to a fresh one."""

import argparse
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SQL = "database.dump"
DOCUMENTS = "documents.tar"
MANIFEST = "manifest.json"


def compose(project, *args, **kwargs):
    return subprocess.run(
        ["docker", "compose", "--project-name", project, *args], cwd=ROOT, check=True, **kwargs,
    )


def volumes(project):
    return subprocess.check_output(
        ["docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
         "--format", "{{.Name}}"], text=True,
    ).splitlines()


def ensure_offline(project):
    active = compose(project, "ps", "--status", "running", "--services", capture_output=True, text=True)
    if set(active.stdout.split()) - {"db"}:
        raise ValueError("Stop the workspace services before continuing. Only the database may be running.")


def start_database(project):
    compose(project, "up", "-d", "--wait", "--wait-timeout", "90", "db")


def storage(project, operation, **kwargs):
    return compose(project, "run", "--rm", "--no-deps", "-T", "api",
                   "python", "-m", "research.snapshot", operation, **kwargs)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def backup(project, path):
    ensure_offline(project)
    expected = {f"{project}_postgres-data", f"{project}_document-data"}
    if not expected.issubset(volumes(project)):
        raise ValueError("Source database or document volume is missing")
    path.mkdir(mode=0o700)
    try:
        start_database(project)
        with (path / SQL).open("xb") as target:
            compose(project, "exec", "-T", "db", "pg_dump", "-U", "research", "-Fc",
                    "--no-owner", "--no-privileges", "research", stdout=target)
        with (path / DOCUMENTS).open("xb") as target:
            export = storage(project, "export", stdout=target, stderr=subprocess.PIPE, text=True)
        marker = "SNAPSHOT_INVENTORY "
        records = [line.removeprefix(marker) for line in export.stderr.splitlines() if line.startswith(marker)]
        if len(records) != 1:
            raise ValueError("Snapshot process did not return an inventory")
        inventory = json.loads(records[0])
        manifest = {
            "format": 1,
            "workspace": project,
            "inventory": inventory,
            "archives": {name: sha256(path / name) for name in (SQL, DOCUMENTS)},
        }
    finally:
        compose(project, "stop", "db")
    pending = path / (MANIFEST + ".tmp")
    pending.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    pending.rename(path / MANIFEST)
    print(json.dumps({key: inventory[key] for key in ("documents", "pages", "passages")}))


def restore(project, path):
    manifest = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
    if manifest["format"] != 1 or manifest["workspace"] == project:
        raise ValueError("Use a supported snapshot and a different workspace name")
    if set(manifest["archives"]) != {SQL, DOCUMENTS}:
        raise ValueError("Unexpected snapshot archive list")
    for name in (SQL, DOCUMENTS):
        if sha256(path / name) != manifest["archives"][name]:
            raise ValueError(f"{name} failed its SHA-256 check")
    containers = compose(project, "ps", "-a", "-q", capture_output=True, text=True).stdout.strip()
    if volumes(project) or containers:
        raise ValueError("Restore requires a new Compose project with no containers or volumes")
    compose(project, "build", "api")
    try:
        start_database(project)
        with (path / SQL).open("rb") as source:
            compose(project, "exec", "-T", "db", "pg_restore", "-U", "research", "-d", "research",
                    "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges", stdin=source)
        with (path / DOCUMENTS).open("rb") as source:
            report = storage(project, "import", stdin=source, stdout=subprocess.PIPE, text=True)
        inventory = json.loads(report.stdout)
        if inventory != manifest["inventory"]:
            raise ValueError("Restored file digests or record counts differ from the snapshot")
    finally:
        compose(project, "stop", "db")
    print(json.dumps({key: inventory[key] for key in ("documents", "pages", "passages")}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore"))
    parser.add_argument("project", help="explicit Compose project name")
    parser.add_argument("snapshot", type=Path, help="directory on privately controlled, encrypted storage")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.project):
        parser.error("Provide a valid, explicit Compose project name")
    started = time.monotonic()
    action = backup if args.operation == "backup" else restore
    try:
        action(args.project, args.snapshot.resolve())
    except subprocess.CalledProcessError as error:
        if error.stderr:
            parser.exit(1, f"Snapshot operation failed: {error.stderr.strip()}\n")
        parser.exit(1, f"Snapshot operation failed: {error}\n")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Snapshot operation failed: {error}\n")
    print(f"{args.operation}: {time.monotonic() - started:.2f} seconds")


if __name__ == "__main__":
    main()
