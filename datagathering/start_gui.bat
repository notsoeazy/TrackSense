@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run the Windows setup steps in README.md first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "laptop\gui.py"
if errorlevel 1 pause
