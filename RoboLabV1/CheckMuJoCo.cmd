@echo off
setlocal
cd /d "%~dp0"
if defined CONDA_PREFIX (
  python -X utf8 check_sim.py
) else if exist "%USERPROFILE%\anaconda3\python.exe" (
  "%USERPROFILE%\anaconda3\python.exe" -X utf8 check_sim.py
) else (
  python -X utf8 check_sim.py
)
pause
