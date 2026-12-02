# Requires Docker Desktop with Linux containers and Docker Compose.
param(
    [ValidateRange(1024, 65535)]
    [int]$Port = 8766,
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$demoEnvironment = @{}
try {
    foreach ($name in @('RESEARCH_OWNER_SECRET', 'RESEARCH_PORT', 'RESEARCH_PYTHON_IMAGE')) {
        $demoEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }

    $project = 'research-intelligence-demo'
    $file = '.env.demo'
    $firstLaunch = -not (Test-Path -LiteralPath $file -PathType Leaf)
    if ($firstLaunch) {
        if ($Stop) { throw 'The demo has no .env.demo configuration in this folder.' }
        $volumes = docker volume ls --filter "label=com.docker.compose.project=$project" --format '{{.Name}}'
        if ($LASTEXITCODE) { throw 'Start Docker Desktop in Linux container mode.' }
        if ($volumes) { throw 'The demo project already exists. Run from the folder with its original .env.demo.' }

        $secret = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
        $stream = [IO.File]::Open((Join-Path $PSScriptRoot $file), 'CreateNew', 'Write', 'None')
        try {
            $bytes = [Text.Encoding]::ASCII.GetBytes("RESEARCH_OWNER_SECRET=$secret`nRESEARCH_PORT=$Port`n")
            $stream.Write($bytes, 0, $bytes.Length)
        } finally {
            $stream.Dispose()
        }
    }

    $settings = Get-Content -LiteralPath $file
    if (@($settings | Where-Object { $_ -match '^RESEARCH_OWNER_SECRET=[a-f0-9]{64}$' }).Count -ne 1) {
        throw 'Invalid owner secret in .env.demo. Keep the 64-character generated value.'
    }
    $savedPort = @($settings | Where-Object { $_ -match '^RESEARCH_PORT=[0-9]{4,5}$' })
    if ($savedPort.Count -ne 1) { throw 'Set one RESEARCH_PORT in .env.demo.' }
    $demoPort = [int]($savedPort[0].Split('=')[1])
    if ($demoPort -lt 1024 -or $demoPort -gt 65535) { throw 'The demo port must be between 1024 and 65535.' }
    if ($PSBoundParameters.ContainsKey('Port') -and $Port -ne $demoPort) {
        throw 'For an existing demo, change RESEARCH_PORT in .env.demo after stopping it.'
    }

    $compose = @('compose', '--env-file', $file, '--project-name', $project, '-f', 'compose.yaml')
    if ($Stop) {
        docker @compose stop
        if ($LASTEXITCODE) { throw 'Docker Compose could not stop the demo.' }
        return
    }

    $build = @()
    if ($firstLaunch) { $build = @('--build') }
    docker @compose up @build -d --wait --wait-timeout 90
    if ($LASTEXITCODE) { throw 'Docker Compose could not start the demo.' }
    docker @compose run --rm --no-deps -T -e RESEARCH_DEMO_SEED=1 api python -m research.demo
    if ($LASTEXITCODE) { throw 'Could not load the demo fixtures.' }
    Write-Output "Open http://127.0.0.1:$demoPort/ and use RESEARCH_OWNER_SECRET from .env.demo."
} finally {
    foreach ($name in $demoEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $demoEnvironment[$name], 'Process')
    }
    Pop-Location
}
