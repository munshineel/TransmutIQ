@echo off
REM TransmutIQ - offline demo mode on Windows: rebuild everything from the synthetic data and start the app.
REM No Groq key, Databricks or Power BI needed. An existing warehouse is copied to data\backups\ first.
REM Usage: scripts\run_demo.bat   (from any folder)
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\activate.bat" (
  call ".venv\Scripts\activate.bat"
) else (
  echo No .venv found. Run: powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
  exit /b 1
)
python scripts\run_demo.py --launch
exit /b %errorlevel%
