@echo off
REM TransmutIQ - start the Streamlit application on Windows (offline by default).
REM Usage: double-click, or run "scripts\run_app.bat" from the project folder.
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
if not exist "data\transmutiq.duckdb" (
  echo The DuckDB warehouse does not exist yet. Building the offline demo data first...
  python scripts\run_demo.py || goto :error
)
python -m streamlit run src\transmutiq\app\main.py --server.headless false
goto :eof
:error
echo Building the warehouse failed. See the messages above.
exit /b 1
