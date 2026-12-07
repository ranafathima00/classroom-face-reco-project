@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\streamlit.exe" (
    echo Virtual environment not found.
    echo Run: python -m venv .venv  then  pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting browser version...
echo Open this link if it does not open automatically: http://localhost:8501
echo.

".venv\Scripts\streamlit.exe" run app_streamlit.py --server.address 127.0.0.1 --server.port 8501 --server.headless false

pause
