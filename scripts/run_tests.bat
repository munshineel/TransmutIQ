@echo off
REM TransmutIQ - run the full test suite on Windows (offline; the live Groq test stays skipped).
REM Usage: scripts\run_tests.bat            full suite (about 10-20 minutes on Windows)
REM        scripts\run_tests.bat -k stage8  any extra pytest arguments are passed through
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\activate.bat" (
  call ".venv\Scripts\activate.bat"
) else (
  echo No .venv found. Run: powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
  exit /b 1
)
set LLM_MODE=mock
set RUN_LIVE_LLM_TESTS=
python -m compileall -q src scripts tests app || goto :error
python -m pytest -q %*
exit /b %errorlevel%
:error
echo Compilation failed. See the messages above.
exit /b 1
