@echo off
setlocal
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" "%~dp0main.py" --config "%~dp0config\task.yaml" --copy-original-adgroups
pause
endlocal
