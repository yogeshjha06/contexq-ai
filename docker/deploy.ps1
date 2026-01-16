# ContexQ Docker Compose Deployment
param(
    [ValidateSet('up', 'down', 'restart', 'logs', 'status', 'build', 'clean')]
    [string]$Action = 'up',
    [string]$Service = 'all',
    [switch]$Build,
    [switch]$Detach = $true
)

function Write-Color { param($Msg, $Color = "White"); Write-Host $Msg -ForegroundColor $Color }

function Start-Stack {
    Write-Color "`n=== Starting Stack ===" "Cyan"
    $args = @('up'); if ($Detach) { $args += '-d' }; if ($Build) { $args += '--build' }; if ($Service -ne 'all') { $args += $Service }
    Push-Location $PSScriptRoot; docker compose $args; $code = $LASTEXITCODE; Pop-Location
    if ($code -eq 0) { Write-Color "`nStack started!" "Green"; Start-Sleep 2; Show-Status; Show-Info }
}

function Stop-Stack {
    Write-Color "`n=== Stopping Stack ===" "Cyan"
    Push-Location $PSScriptRoot; if ($Service -eq 'all') { docker compose down } else { docker compose stop $Service }; Pop-Location
    Write-Color "Stack stopped" "Green"
}

function Restart-Stack {
    Push-Location $PSScriptRoot; docker compose restart $Service; Pop-Location
    Write-Color "Stack restarted" "Green"
}

function Show-Logs {
    Push-Location $PSScriptRoot; docker compose logs --tail=50 -f $Service; Pop-Location
}

function Show-Status {
    Push-Location $PSScriptRoot; docker compose ps; Pop-Location
}

function Build-Images {
    Push-Location $PSScriptRoot; docker compose build; Pop-Location
}

function Clean-Stack {
    Write-Color "WARNING: Remove all data?" "Red"
    if ((Read-Host "(yes/no)") -eq 'yes') {
        Push-Location $PSScriptRoot; docker compose down -v; docker rmi contexq-unified:latest -f 2>$null; Pop-Location
    }
}

function Show-Info {
    Write-Color "`nAccess at:" "Cyan"
    Write-Color "  API: http://localhost:8000" "Green"
    Write-Color "  MinIO: http://localhost:9001 (admin/password123)" "Green"
}

Write-Color "`nContexQ Docker Deployment`n" "Cyan"
docker info >$null 2>&1; if ($LASTEXITCODE -ne 0) { Write-Color "Docker not running!" "Red"; exit 1 }

switch ($Action) {
    'up' { Start-Stack }
    'down' { Stop-Stack }
    'restart' { Restart-Stack }
    'logs' { Show-Logs }
    'status' { Show-Status }
    'build' { Build-Images }
    'clean' { Clean-Stack }
}
Write-Color "`nDone!" "Green"
