param(
    [string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $OutputPath) {
    $OutputPath = Join-Path $repoRoot ("backups\postgres-{0}.dump" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
$OutputPath = [System.IO.Path]::GetFullPath($OutputPath)
$outputDirectory = Split-Path -Parent $OutputPath
New-Item -ItemType Directory -Force -Path $outputDirectory | Out-Null

Push-Location $repoRoot
try {
    docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/healthcare-lead-intelligence.dump'
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    docker compose cp db:/tmp/healthcare-lead-intelligence.dump $OutputPath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Output "PostgreSQL backup created at $OutputPath"
}
finally {
    docker compose exec -T db rm -f /tmp/healthcare-lead-intelligence.dump 2>$null | Out-Null
    Pop-Location
}