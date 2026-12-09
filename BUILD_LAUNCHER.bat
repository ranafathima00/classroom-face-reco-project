@echo off
cd /d "%~dp0"

REM PyInstaller is invoked through Python (some machines block the .exe
REM shim) and the build folder lives in TEMP so OneDrive file locks cannot
REM interrupt a rebuild.
set "WORK=%TEMP%\opencode\pyi_launcher"

echo Rebuilding ClassroomAttendanceLauncher.exe...
echo.

.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --clean --onefile --noconsole --name ClassroomAttendanceLauncher --icon "%~dp0assets\app.ico" --distpath "%~dp0." --workpath "%WORK%" --specpath "%WORK%" "%~dp0launcher.py"

echo.
echo Done. Double-click ClassroomAttendanceLauncher.exe to start.
pause
