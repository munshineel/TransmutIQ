@echo off
REM TransmutIQ - start the Streamlit application on Windows (offline by default).
REM Usage: double-click, or run "scripts\run_app.bat" from the project folder.
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
if not exist "data\transmutiq.duckdb" (
  echo The DuckDB warehouse does not exist yet. Building it offline...
  python scripts\run_data_pipeline.py --full-refresh || goto :error
  python scripts\run_process_discovery.py --mock || goto :error
  python scripts\run_prioritization.py || goto :error
  python scripts\process_invoice_documents.py || goto :error
  python scripts\run_exception_agent.py run --full-refresh || goto :error
)
python -m streamlit run src\transmutiq\app\main.py --server.headless false
goto :eof
:error
echo Building the warehouse failed. See the messages above.
exit /b 1
