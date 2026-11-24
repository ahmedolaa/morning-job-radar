@echo off
rem Morning Job Radar launcher for Windows Task Scheduler.
rem Scheduled tasks may not get the same PATH as a terminal, so the folders
rem for claude (npm) and node are added explicitly. Output goes to .tmp\scheduler.log.
setlocal
set "PATH=C:\Users\ahmed\AppData\Roaming\npm;C:\Program Files\nodejs;%PATH%"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
if not exist ".tmp" mkdir ".tmp"
echo ===== %DATE% %TIME% scheduled run start >> ".tmp\scheduler.log"
".venv\Scripts\python.exe" -u "tools\run_radar.py" >> ".tmp\scheduler.log" 2>&1
echo ===== %DATE% %TIME% exit code %ERRORLEVEL% >> ".tmp\scheduler.log"
exit /b %ERRORLEVEL%
