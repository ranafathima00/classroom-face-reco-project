@echo off
cd /d "%~dp0"

echo Rebuilding ClassroomAttendanceLauncher.exe...
echo.

.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\pyinstaller.exe --clean --onefile --noconsole --name ClassroomAttendanceLauncher --icon assets\app.ico --distpath . --workpath build_launcher --specpath build_launcher launcher.py

echo.
echo Done. Double-click ClassroomAttendanceLauncher.exe to start.
pause
