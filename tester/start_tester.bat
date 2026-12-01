@echo off
cd /d "%~dp0"
if exist "..\datagathering\.venv\Scripts\python.exe" (
  "..\datagathering\.venv\Scripts\python.exe" viewer.py
) else (
  py -3 viewer.py
)
if errorlevel 1 pause
