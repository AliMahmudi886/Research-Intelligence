# Research Intelligence local demo

The [v0.10.1-demo release](https://github.com/AliMahmudi886/Research-Intelligence/releases/tag/v0.10.1-demo) contains a runnable source ZIP and its SHA-256 checksum. Extract the entire ZIP into a new folder. The first launch needs Docker Desktop in Linux container mode on Windows or macOS, or Docker Engine with Docker Compose on Linux. It downloads the pinned base images and build dependencies. The seeded workflow runs locally and can be used without access to Crossref or another model or data service after the build.

To verify the archive, compare the released SHA-256 file with `Get-FileHash -Algorithm SHA256 research-intelligence-demo-v0.10.1-demo.zip` in PowerShell, or `shasum -a 256 research-intelligence-demo-v0.10.1-demo.zip` in a POSIX shell.

## Start and sign in

In PowerShell, from the extracted folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start-Demo.ps1
```

On macOS or Linux:

```sh
sh start-demo.sh
```

Open [the demo](http://127.0.0.1:8766/) after the launcher reports **Demo ready**. Open `.env.demo` with a local text editor and enter the value of `RESEARCH_OWNER_SECRET` on the sign-in screen. The launcher generates this secret on first use and reuses it on subsequent starts. Keep the file private and use the same extracted folder for later runs. The demo has its own Compose project and volumes.

If the port is occupied, on the first Windows launch pass `-Port 8785` after the script name. To change it later on any platform, stop the demo, edit `RESEARCH_PORT` in `.env.demo` and start it again. Use the loopback address printed by the launcher.

If you already run an older demo, keep the same Compose project and private `.env.demo`. Copy the configuration locally into the new extracted folder, then run `docker compose --env-file .env.demo -p research-intelligence-demo up --build -d web` there to rebuild the frontend with the new files.

## Walk through the seeded project

1. Open **Mosaic retrieval study (synthetic demo)**. The library has two fictional publications, Atlas and Beacon. Their PDF text, reported values and publication metadata were created for this demo.
2. Under **Find evidence in your PDFs**, choose **Try sample search**, or switch to **Ask a question** and choose **Try sample questions**. The first question has evidence and the second has no matching passages. Open the Atlas result to inspect the highlighted PDF page. Use **Jump to highlight** or **Copy passage link** in the reader, and **Back to evidence search** to return to the results.
3. In **Scientific evidence** inside the reader, open a seeded extraction and choose **Dataset** or **Limitation**. Inspect the PDF anchor before recording a review. Extraction proposals are seeded, and accepting them requires an explicit review. Use **Compare & explore** in the sidebar to see how missing reviews and conflicting protocols affect comparison.
4. Go to **Notes & review**, then select **Mosaic demo literature review**. Read revision 1 and its two bibliographic citations. Confirm permission and approve that revision to enable **Download approved Markdown**. **Download library BibTeX** is available independently. Project notes include the same walkthrough in brief.

| Evidence search | PDF passage and highlight |
|---|---|
| ![Evidence search results showing the two synthetic source records](docs/demo/evidence-search.png) | ![Bundled Atlas PDF with a cited passage highlighted](docs/demo/pdf-passage.png) |

To add a document to a separate project, open **Paper library**, find a publication and choose **Save and open PDF reader**. Select a PDF and confirm permission to process it. When **PDF ready** appears, use **Search project PDFs** to look for text. The library shows whether each paper still needs a PDF.

## Stop, inspect or recover

On Windows run `powershell -NoProfile -ExecutionPolicy Bypass -File .\Start-Demo.ps1 -Stop`. On macOS or Linux run `sh start-demo.sh stop`. Stopping keeps local changes. From the same folder, use `docker compose --env-file .env.demo -p research-intelligence-demo ps` or replace `ps` with `logs api worker parser` to investigate a startup error. The [local recovery guide](LOCAL_RECOVERY.md) covers backup, restore and erasure. It also explains how to pass the demo's private configuration to the recovery tool.

The [OpenAPI schema](http://127.0.0.1:8766/v1/openapi.json) describes the metadata, document, research and workspace endpoints. [API usage and provider policy](API.md) includes example requests. The [handover checks](PHASE_10_GATE.md) record the tested environment and scope.
