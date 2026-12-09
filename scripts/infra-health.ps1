$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    $rows = docker compose ps --format json
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    $containers = @($rows | Where-Object { $_.Trim() } | ForEach-Object { $_ | ConvertFrom-Json })
    if ($containers.Count -eq 0) {
        Write-Error 'No Compose containers found. Start the stack first.'
        exit 1
    }

    $containers | Select-Object Service, State, Health | Format-Table -AutoSize
    $unhealthy = @($containers | Where-Object { $_.State -ne 'running' -or $_.Health -ne 'healthy' })
    if ($unhealthy.Count -gt 0) {
        exit 1
    }
}
finally {
    Pop-Location
}