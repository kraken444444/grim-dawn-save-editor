@echo off
rem Grim Dawn Save Editor launcher
cd /d "%~dp0"
python gui\app.py
if errorlevel 1 (
  echo.
  echo The editor exited with an error. If packages are missing, run:
  echo    python -m pip install --user PySide6 lz4
  pause
)
