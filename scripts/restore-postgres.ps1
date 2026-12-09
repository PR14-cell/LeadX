param(
    [Parameter(Mandatory = $true)]
    [string]$BackupPath
)

$ErrorActionPreference = 'Stop'
$BackupPath = (Resolve-Path -LiteralPath $BackupPath).Path
if (-not (Test-Path -LiteralPath $BackupPath -PathType Leaf)) {
    throw "Backup file not found: $BackupPath"
}

Write-Warning 'Restore can replace database objects represented in this backup. Take a fresh backup and verify the target first.'
$confirmation = Read-Host 'Type RESTORE to continue'
if ($confirmation -cne 'RESTORE') {
    Write-Output 'Restore cancelled.'
    exit 1
}

$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    docker compose cp $BackupPath db:/tmp/healthcare-lead-intelligence-restore.dump
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    docker compose exec -T db sh -c 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/healthcare-lead-intelligence-restore.dump'
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Output 'PostgreSQL restore completed.'
}
finally {
    docker compose exec -T db rm -f /tmp/healthcare-lead-intelligence-restore.dump 2>$null | Out-Null
    Pop-Location
}