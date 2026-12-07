@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found.
    echo Run: python -m venv .venv  then  pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting browser version...
echo Open this link if it does not open automatically: http://127.0.0.1:8501
echo.
echo Login: admin / admin123
echo.

".venv\Scripts\python.exe" -m streamlit run app_streamlit.py --server.address 127.0.0.1 --server.port 8501 --server.headless false

pause
