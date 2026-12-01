@echo off
REM TransmutIQ - run the full test suite on Windows (offline; the live Groq test stays skipped).
REM Usage: scripts\run_tests.bat            full suite
REM        scripts\run_tests.bat -k stage8  any extra pytest arguments are passed through
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
set LLM_MODE=mock
set RUN_LIVE_LLM_TESTS=
python -m compileall -q src scripts tests app || goto :error
python -m pytest -q %*
exit /b %errorlevel%
:error
echo Compilation failed. See the messages above.
exit /b 1
