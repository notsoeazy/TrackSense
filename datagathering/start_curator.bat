@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import numpy, matplotlib" >nul 2>nul
  if not errorlevel 1 (
    ".venv\Scripts\python.exe" "curator\gui.py" %*
    if errorlevel 1 pause
    exit /b %errorlevel%
  )
)
py -3 "curator\gui.py" %*
if errorlevel 1 pause
