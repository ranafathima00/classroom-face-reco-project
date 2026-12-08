@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found.
    echo Run: python -m venv .venv  then  pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting the installable app (PWA)...
echo Open http://localhost:8501
echo.
echo In Chrome or Edge click the Install icon in the address bar
echo to add Classroom Attendance as an app.
echo.

".venv\Scripts\python.exe" pwa_app.py

pause
