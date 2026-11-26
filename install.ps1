param(
    [switch]$DryRun,
    [switch]$ScheduleBackup
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

Write-Host "SmartAlexa - installationsforberedelser"
Write-Host "---------------------------------------"

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw "Python hittades inte i PATH." }
$version = & python --version 2>&1
Write-Host "Python: $version"

if (-not (Test-Path ".env.example")) { throw ".env.example saknas." }
if (Test-Path ".env") {
    Write-Host ".env finns redan - lamnas orord."
} elseif ($DryRun) {
    Write-Host "Skulle skapa .env fran .env.example"
} else {
    Copy-Item ".env.example" ".env"
    Write-Host "Skapade .env (ifyll API-nyckel dar senare)."
}

foreach ($folder in @("data", "backups")) {
    if (Test-Path $folder) {
        Write-Host "$folder finns redan."
    } elseif ($DryRun) {
        Write-Host "Skulle skapa mappen $folder"
    } else {
        New-Item -ItemType Directory -Path $folder | Out-Null
        Write-Host "Skapade $folder"
    }
}

if ($DryRun) {
    Write-Host "Skulle kora: python test_smoke.py"
} else {
    & python test_smoke.py
    if ($LASTEXITCODE -ne 0) { throw "Testerna misslyckades." }
}

if ($ScheduleBackup) {
    $taskName = "SmartAlexaBackup"
    $command = "`"$root\backup-daily.cmd`""
    if ($DryRun) {
        Write-Host "Skulle registrera schemalagd uppgift: $taskName"
    } else {
        schtasks /create /tn $taskName /tr $command /sc daily /st 03:00 /f | Out-Null
        Write-Host "Registrerade $taskName (dagligen 03:00)."
    }
}

Write-Host "---------------------------------------"
if ($DryRun) {
    Write-Host "Dry run klart - inget andrades."
} else {
    Write-Host "Klart. Starta med: run.bat"
}
