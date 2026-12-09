@echo off
cd /d "%~dp0"
REM One-click desktop app launcher for Classroom Attendance.
REM Starts the local server (if needed) and opens the site in its own
REM borderless Edge/Chrome app window. Falls back to the default browser.

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" launcher.py
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    start "" ".venv\Scripts\python.exe" launcher.py
    exit /b 0
)

echo Virtual environment not found.
echo Run: python -m venv .venv  then  pip install -r requirements.txt
pause
exit /b 1
