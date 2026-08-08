@echo off
setlocal
cd /d "%~dp0"

:continuous
cls
echo TikTok Ads Monitor
echo.
echo Live continuous mode is starting.
echo Close this window or press Ctrl+C to stop.
echo.
"TikTokAdsMonitor.exe" --config "config\task.yaml"
set "exit_code=%ERRORLEVEL%"
if "%exit_code%"=="130" exit /b 0
if "%exit_code%"=="2" exit /b 2
echo Bot process exited; restarting in 5 seconds (exit code: %exit_code%).
timeout /t 5 /nobreak >nul
goto continuous
