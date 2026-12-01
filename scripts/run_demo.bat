@echo off
REM TransmutIQ - offline demo mode on Windows: rebuild everything from the synthetic data and start the app.
REM No Groq key, Databricks or Power BI needed. Usage: scripts\run_demo.bat
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
python scripts\run_demo.py --launch
exit /b %errorlevel%
