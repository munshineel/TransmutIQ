@echo off
REM TransmutIQ - start the Streamlit application on Windows (offline by default).
REM Usage: double-click, or run "scripts\run_app.bat" from any folder. Stop with Ctrl+C.
REM Builds the offline demo warehouse first if data\transmutiq.duckdb is missing (an existing one is never touched).
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\activate.bat" (
  call ".venv\Scripts\activate.bat"
) else (
  echo No .venv found. Run the one-time setup first:
  echo   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
  exit /b 1
)
python -c "import transmutiq, streamlit" 2>nul || (
  echo TransmutIQ is not installed in .venv. Re-run scripts\setup_windows.ps1 ^(it is safe to repeat^).
  exit /b 1
)
if not exist "data\transmutiq.duckdb" (
  echo The DuckDB warehouse does not exist yet. Building the offline demo data first...
  python scripts\run_demo.py || goto :error
)
python -m streamlit run src\transmutiq\app\main.py --server.headless false
goto :eof
:error
echo Building the warehouse failed. See the messages above, or docs\guides\WINDOWS_INSTALLATION.md ^(Recovery^).
exit /b 1
