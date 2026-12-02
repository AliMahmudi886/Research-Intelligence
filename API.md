# Local HTTP API

Use the origin printed by the demo launcher, normally `http://127.0.0.1:8766`. The built workspace proxies `/v1` on that origin. The [OpenAPI schema](http://127.0.0.1:8766/v1/openapi.json) lists request parameters, models and response shapes. Set the exact browser origin on every state-changing request. Sign in once and keep the session cookie in memory for the remaining requests. Scope each private request to the intended project.

```powershell
$base = 'http://127.0.0.1:8766'
$secretLine = Get-Content -LiteralPath .env.demo | Where-Object { $_ -like 'RESEARCH_OWNER_SECRET=*' }
$credentials = @{ secret = $secretLine.Split('=', 2)[1] } | ConvertTo-Json
$headers = @{ Origin = $base }
Invoke-RestMethod "$base/v1/session" -Method Post -Headers $headers -ContentType 'application/json' `
    -Body $credentials -SessionVariable session | Out-Null
$projects = @(Invoke-RestMethod "$base/v1/projects" -WebSession $session)
$project = $projects | Where-Object { $_.name -eq 'Mosaic retrieval study (synthetic demo)' } | Select-Object -First 1
$query = @{ mode = 'answer'; terms = @('Which Mosaic synthetic evaluation corpus?', 'Unrecorded satellite readings') } |
    ConvertTo-Json
$results = Invoke-RestMethod "$base/v1/projects/$($project.id)/research-search" -Method Post -WebSession $session `
    -Headers $headers -ContentType 'application/json' -Body $query
$results.parts | Select-Object status, reason
```

Use the result's `paper_id`, `document_id`, `parse_run_id`, and `passage_id` to read the exact citation at `GET /v1/projects/{project_id}/papers/{paper_id}/documents/{document_id}/runs/{run_id}/passages/{passage_id}`. The response contains the excerpt, offsets and SHA-256. Markdown export is a separate workflow requiring approval of an exact revision and digest. Use the workspace routes documented by OpenAPI to create, inspect and approve a draft.

The seeded demo uses local lexical search and a deterministic parser and extractor. There are no model credentials or dispatch. A user who selects **Search Crossref** or explicitly checks a Crossref record makes a public metadata request. The seeded PDFs, search questions, reviewed evidence and drafts stay in the local workspace. See the [provider strategy](DATA_SOURCE_STRATEGY.md), [privacy policy](SECURITY_AND_PRIVACY.md) and [benchmark limitations](PHASE_9_GATE.md).
