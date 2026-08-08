param(
    [switch]$SkipTests,
    [string]$ReleaseName = "TikTokAdsMonitor"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$ReleaseRoot = Join-Path $Root "release\$ReleaseName"
$ReleaseZip = Join-Path $Root "release\$ReleaseName.zip"
$ExeName = "TikTokAdsMonitor.exe"
$GuiExeName = "TikTokAdsMonitorGUI.exe"

function Open-ReadSharedWithRetry {
    param(
        [string]$Path,
        [int]$Retries = 10
    )

    for ($i = 1; $i -le $Retries; $i++) {
        try {
            return [System.IO.File]::Open(
                $Path,
                [System.IO.FileMode]::Open,
                [System.IO.FileAccess]::Read,
                [System.IO.FileShare]::ReadWrite
            )
        } catch {
            if ($i -eq $Retries) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
}

function Invoke-ZipDirectory {
    param(
        [string]$SourceDirectory,
        [string]$DestinationPath
    )

    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem

    $SourceRoot = (Resolve-Path -LiteralPath $SourceDirectory).Path
    $DestinationFullPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DestinationPath)
    $DestinationParent = Split-Path -Parent $DestinationFullPath
    New-Item -ItemType Directory -Force $DestinationParent | Out-Null
    if (Test-Path $DestinationFullPath) { Remove-Item -Force $DestinationFullPath }

    $BaseUri = [Uri]($SourceRoot.TrimEnd('\') + '\')
    $ZipStream = [System.IO.File]::Open(
        $DestinationFullPath,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::None
    )
    try {
        $Archive = [System.IO.Compression.ZipArchive]::new($ZipStream, [System.IO.Compression.ZipArchiveMode]::Create)
        try {
            Get-ChildItem -LiteralPath $SourceRoot -Recurse -File | ForEach-Object {
                $RelativePath = [Uri]::UnescapeDataString($BaseUri.MakeRelativeUri([Uri]$_.FullName).ToString())
                $Entry = $Archive.CreateEntry($RelativePath, [System.IO.Compression.CompressionLevel]::Optimal)
                $EntryStream = $Entry.Open()
                try {
                    $InputStream = Open-ReadSharedWithRetry -Path $_.FullName
                    try {
                        $InputStream.CopyTo($EntryStream)
                    } finally {
                        $InputStream.Dispose()
                    }
                } finally {
                    $EntryStream.Dispose()
                }
            }
        } finally {
            $Archive.Dispose()
        }
    } catch {
        $ZipStream.Dispose()
        if (Test-Path $DestinationFullPath) { Remove-Item -Force $DestinationFullPath }
        throw
    } finally {
        $ZipStream.Dispose()
    }
}

if (-not (Test-Path $Python)) {
    throw "Missing .venv Python. Run setup or create .venv before building."
}

Push-Location $Root
try {
    if (-not $SkipTests) {
        & $Python -m pytest tests -q
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
    if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
    if (Test-Path $ReleaseRoot) { Remove-Item -Recurse -Force $ReleaseRoot }
    if (Test-Path $ReleaseZip) { Remove-Item -Force $ReleaseZip }
    New-Item -ItemType Directory -Force $ReleaseRoot | Out-Null

    & $Python -m PyInstaller `
        --noconfirm `
        --clean `
        --onefile `
        --console `
        --name "TikTokAdsMonitor" `
        --add-data "tiktok_workflow_compiled.pyc;." `
        --collect-all playwright `
        "main.py"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    & $Python -m PyInstaller `
        --noconfirm `
        --clean `
        --onefile `
        --windowed `
        --name "TikTokAdsMonitorGUI" `
        "gui_app.py"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Copy-Item -LiteralPath (Join-Path $Root "dist\TikTokAdsMonitor.exe") -Destination (Join-Path $ReleaseRoot $ExeName)
    Copy-Item -LiteralPath (Join-Path $Root "dist\TikTokAdsMonitorGUI.exe") -Destination (Join-Path $ReleaseRoot $GuiExeName)
    New-Item -ItemType Directory -Force (Join-Path $ReleaseRoot "config") | Out-Null
    $ReleaseConfig = Join-Path $ReleaseRoot "config\task.yaml"
    Copy-Item -LiteralPath (Join-Path $Root "config\task.yaml") -Destination $ReleaseConfig
    $releaseConfigText = Get-Content -Raw -Encoding UTF8 -LiteralPath $ReleaseConfig
    $releaseConfigText = $releaseConfigText -replace "(?m)^(\s*dry_run:\s*)(true|false)\s*$", '${1}false'
    Set-Content -Encoding UTF8 -LiteralPath $ReleaseConfig -Value $releaseConfigText
    Copy-Item -LiteralPath (Join-Path $Root "USER_MANUAL.md") -Destination (Join-Path $ReleaseRoot "README.md")
    Copy-Item -LiteralPath (Join-Path $Root "USER_MANUAL.md") -Destination (Join-Path $ReleaseRoot "USER_MANUAL.md")
    Copy-Item -LiteralPath (Join-Path $Root "release_start_menu.bat") -Destination (Join-Path $ReleaseRoot "start_menu.bat")
    Copy-Item -LiteralPath (Join-Path $Root "release_start_copy_top3.bat") -Destination (Join-Path $ReleaseRoot "start_copy_top3.bat")
    Invoke-ZipDirectory -SourceDirectory $ReleaseRoot -DestinationPath $ReleaseZip

    Write-Host "Release package ready: $ReleaseRoot" -ForegroundColor Green
    Write-Host "Release zip ready: $ReleaseZip" -ForegroundColor Green
} finally {
    Pop-Location
}
