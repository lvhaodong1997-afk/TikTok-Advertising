param(
    [switch]$OnceDryRun
)

$ErrorActionPreference = "Stop"
$RestartDelaySeconds = 5

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Config = Join-Path $Root "config\task.yaml"
$Main = Join-Path $Root "main.py"

function Show-Header {
    Clear-Host
    Write-Host "TikTok Ads Monitor" -ForegroundColor Cyan
    Write-Host "Workspace: $Root"
    Write-Host ""
}

function Require-File($Path, $Message) {
    if (-not (Test-Path $Path)) {
        Write-Host $Message -ForegroundColor Red
        throw "Missing required file: $Path"
    }
}

function Get-DryRunValue {
    $content = Get-Content -Raw -Encoding UTF8 -LiteralPath $Config
    if ($content -match "(?m)^\s*dry_run:\s*(true|false)\s*$") {
        return $Matches[1]
    }
    return "unknown"
}

function Get-BrowserProcessName {
    $content = Get-Content -Raw -Encoding UTF8 -LiteralPath $Config
    if ($content -match "Microsoft/Edge/User Data") {
        return "msedge"
    }
    if ($content -match "Google/Chrome/User Data") {
        return "chrome"
    }
    return $null
}

function Wait-ForChromeProfileUnlock {
    $processName = Get-BrowserProcessName
    if (-not $processName) {
        return
    }
    $browserLabel = if ($processName -eq "msedge") { "Microsoft Edge" } else { "Chrome" }
    while ((Get-Process $processName -ErrorAction SilentlyContinue | Measure-Object).Count -gt 0) {
        Write-Host "Close all $browserLabel windows before running. The bot is configured to reuse your normal $browserLabel login profile." -ForegroundColor Yellow
        $answer = Read-Host "After closing $browserLabel, press Enter to check again, or type KILL to close $browserLabel automatically"
        if ($answer -eq "KILL") {
            Get-Process $processName -ErrorAction SilentlyContinue | Stop-Process -Force
            Start-Sleep -Seconds 2
        }
    }
}

function Show-Status {
    Require-File $Python "Python virtual environment not found. Run: py -3.11 -m venv .venv"
    Require-File $Config "Config file not found: config\task.yaml"
    Require-File $Main "main.py not found."

    $dryRun = Get-DryRunValue
    Write-Host "Config: config\task.yaml"
    Write-Host "dry_run: $dryRun"
    if ($dryRun -eq "true") {
        Write-Host "Mode: safe dry-run. The bot may navigate and sort, but will not close ads." -ForegroundColor Yellow
    } elseif ($dryRun -eq "false") {
        Write-Host "Mode: live. The bot can close ads that match the rule." -ForegroundColor Red
    } else {
        Write-Host "Mode: dry_run value not found. Check config before running." -ForegroundColor Red
    }
    Write-Host ""
}

function Run-Bot($Once, $ForceDryRun) {
    Wait-ForChromeProfileUnlock
    Push-Location $Root
    try {
        if ($Once) {
            if ($ForceDryRun) {
                & $Python $Main --config $Config --once --dry-run
            } else {
                & $Python $Main --config $Config --once
            }
            return
        }
        while ($true) {
            if ($ForceDryRun) {
                & $Python $Main --config $Config --dry-run
            } else {
                & $Python $Main --config $Config
            }
            if ($LASTEXITCODE -eq 130) {
                return
            }
            if ($LASTEXITCODE -eq 2) {
                Write-Host "Another bot instance is already running." -ForegroundColor Yellow
                return
            }
            $exitCode = $LASTEXITCODE
            Write-Host "Bot process exited; restarting in $RestartDelaySeconds seconds (exit code: $exitCode)." -ForegroundColor Yellow
            Start-Sleep -Seconds $RestartDelaySeconds
        }
    } finally {
        Pop-Location
    }
}

function Confirm-LiveRun {
    $dryRun = Get-DryRunValue
    if ($dryRun -ne "false") {
        Write-Host "Live mode requires config/task.yaml dry_run: false." -ForegroundColor Yellow
        Write-Host "Edit config/task.yaml after dry-run logs look correct, then run this option again."
        return $false
    }
    $answer = Read-Host "This can close ads. Type RUN to continue"
    return $answer -eq "RUN"
}

if ($OnceDryRun) {
    Show-Header
    Show-Status
    Run-Bot -Once $true -ForceDryRun $true
    exit $LASTEXITCODE
}

while ($true) {
    Show-Header
    Show-Status
    Write-Host "1. Run one dry-run round"
    Write-Host "2. Run continuous dry-run"
    Write-Host "3. Run live mode"
    Write-Host "4. Show latest log folder"
    Write-Host "5. Exit"
    Write-Host ""

    $choice = Read-Host "Choose"
    switch ($choice) {
        "1" {
            Run-Bot -Once $true -ForceDryRun $true
            Read-Host "Press Enter to return to menu"
        }
        "2" {
            Run-Bot -Once $false -ForceDryRun $true
            Read-Host "Press Enter to return to menu"
        }
        "3" {
            if (Confirm-LiveRun) {
                Run-Bot -Once $false -ForceDryRun $false
            }
            Read-Host "Press Enter to return to menu"
        }
        "4" {
            $Logs = Join-Path $Root "logs"
            if (Test-Path $Logs) {
                Start-Process explorer.exe $Logs
            } else {
                Write-Host "No logs folder yet."
            }
            Read-Host "Press Enter to return to menu"
        }
        "5" {
            exit 0
        }
        default {
            Write-Host "Invalid option." -ForegroundColor Yellow
            Start-Sleep -Seconds 1
        }
    }
}
