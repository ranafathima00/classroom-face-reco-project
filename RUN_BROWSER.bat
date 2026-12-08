@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found.
    echo Run: python -m venv .venv  then  pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting the installable browser version...
echo Open this link if it does not open automatically: http://localhost:8501
echo.
echo Login: admin / admin123
echo Use the Install icon in Chrome/Edge to add it as an app.
echo.

".venv\Scripts\python.exe" pwa_app.py

pause
