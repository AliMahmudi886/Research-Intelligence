# Local backup, restore and erasure

These commands apply to the single-owner Docker Compose profile. Use Python 3.12 from the repository root and keep the original Compose project name, app revision and PostgreSQL major version with each snapshot. Run one maintenance operation at a time and confirm the Docker context and target. The workspace uses the repository directory as the default project name unless Compose has an explicit override. Use the existing name shown by `docker compose ls -a` or the explicit name originally used to start the workspace.

For the demo launchers, the project name is `research-intelligence-demo` and the private config file is `.env.demo`. Pass `--env-file .env.demo` to direct Docker Compose commands. Before running the Python recovery tool, set `COMPOSE_ENV_FILES=.env.demo` for its Compose subprocess (`$env:COMPOSE_ENV_FILES = '.env.demo'` in PowerShell). An explicit `RESEARCH_PORT` process environment value can select a different loopback port for the restored project.

## Take a consistent backup

Use a privately controlled destination on an encrypted volume with access limited to the owner. The backup consists of a PostgreSQL dump, an archive of database-referenced originals and page renders, and a SHA-256 manifest. The tool writes both archives in clear form **within** the supplied volume. Encryption, key recovery, copy retention and backup scheduling belong to the operator. Keep encryption keys separately. The owner sign-in secret stays in private configuration outside the snapshot.

```powershell
$workspace = 'replace-with-current-compose-project'
$snapshot = 'X:\EncryptedResearch\snapshot-YYYY-MM-DD'
docker compose -p $workspace stop
python tools/local_snapshot.py backup $workspace $snapshot
docker compose -p $workspace up -d
```

The backup refuses to run while an application service is active. Leave the workspace stopped until the snapshot command exits. It checks every referenced original and render, and verifies the stored offsets and SHA-256 digest of every passage. In-flight intermediate spool data and unreferenced staging files are omitted. Persisted job leases and completed evidence remain in PostgreSQL. Restored in-flight jobs recover after their leases expire. Treat any directory without a complete manifest as a failed backup. Keep the owner-managed local target of 14 days as a retention decision and record the time and result of each backup. RPO and RTO for a real workspace still require a measured drill.

## Restore to a new workspace

Choose a new Compose project name, use the same release and PostgreSQL major version, and ensure the restored web port will be available. Review the owner’s erasure record before selecting a backup. A snapshot of a workspace later erased must be retired and kept out of restore rotation.

```powershell
$restore = 'research-recovery-check'
$env:RESEARCH_PORT = '8769'
python tools/local_snapshot.py restore $restore $snapshot
docker compose -p $restore up --build -d
```

Start the last command only after a successful restore. The tool verifies both archive digests before touching Docker, refuses destinations with existing workspace containers or volumes, restores PostgreSQL in a single transaction, and rechecks the file hashes and passage integrity with the restored database. The tool leaves database and web access stopped for operator review. Only use snapshots acquired and kept through the owner's trusted storage. Checksums detect corruption. The access controls on the encrypted volume protect trust in the manifest.

Use the private owner configuration with the recovery project. For a fresh session boundary after an incident, provision a new owner secret before serving. Sign in, list expected projects, open a known historical passage and image, run an expected search, and check a previously approved draft with its original revision. Keep a failed restore offline. After confirming the exact disposable destination project name, remove its incomplete volumes and retry using a new recovery project.

## Erase a local workspace

The tested operation covers the entire named Compose workspace. Confirm the project name and the exact database, document and spool volumes before executing the destructive command. Check and retire any snapshots and offline copies covered by the same erasure request. Record workspace name, timestamp, owner and outcome without storing research content. Downloaded exports and external copies are managed by their holders.

```powershell
$erase = 'replace-with-verified-compose-project'
docker volume ls --filter "label=com.docker.compose.project=$erase"
docker compose -p $erase down --volumes
docker volume ls --filter "label=com.docker.compose.project=$erase"
docker compose -p $erase ps --all
```

Verify that both listings are empty after shutdown and volume removal. When validating on a disposable workload, restart the same empty project and confirm that the authenticated project list is empty and old routes return 404. Removing Docker volumes is logical deletion. Disk-level remanence, third-party copies, individual paper or project erasure, and automated tombstone replay across old snapshots are outside this local operation.

## Repeat the synthetic drill

Install the API test requirements so ReportLab is available. Start a newly named Compose workspace on a dedicated loopback port and set the matching test-only owner secret. The seed command requires an empty workspace. The state file tracks generated fixture IDs and hashes and belongs outside the repository. Use two new Compose names and pass the same fixture state file to all three checks. The seed, restore and deletion checks can be run with the following commands at the corresponding stages of the drill.

```powershell
python tools/verify_local.py seed http://127.0.0.1:8768 PATH-TO-NEW-STATE.json
python tools/verify_local.py restored http://127.0.0.1:8769 PATH-TO-NEW-STATE.json
python tools/verify_local.py deleted http://127.0.0.1:8769 PATH-TO-NEW-STATE.json
```

The seed command generates text-native PDFs from source code, opens and validates each evidence link it tests, records upload-to-searchable and request times, and creates a note and approved export for recovery. Use the commands above to save, restore and then erase the disposable Compose state. Keep fixture results and any drill snapshots outside version control.
