@echo off
setlocal
cd /d "%~dp0"

echo TikTok Ads Copy Top 3 Adgroups
echo.
echo This mode copies and publishes the first 3 adgroups under each running campaign once.
echo Close this window or press Ctrl+C to stop.
echo.
"TikTokAdsMonitor.exe" --config "config\task.yaml" --copy-original-adgroups
pause
endlocal
