@echo off
setlocal
cd /d "%~dp0"
"TikTokAdsMonitor.exe" --config "config\task.yaml" --once --dry-run
pause
endlocal
