@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found.
    echo Run: python -m venv .venv  then  pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting desktop Tkinter version...
".venv\Scripts\python.exe" main.py

pause
