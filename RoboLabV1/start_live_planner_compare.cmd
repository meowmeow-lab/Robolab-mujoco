@echo off
setlocal
cd /d "%~dp0"
if exist "..\.venv\Scripts\pythonw.exe" (
    start "" "..\.venv\Scripts\pythonw.exe" "%~dp0live_planner_gui.py"
) else (
    python -X utf8 "%~dp0live_planner_gui.py"
)
if errorlevel 1 pause
