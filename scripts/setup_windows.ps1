# TransmutIQ - one-time Windows setup (PowerShell).
# Usage, from the project folder:
#     powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
#     powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 -Python 3.13 -SkipDemo
#
# What it does:
#   1. finds Python 3.11+ (py launcher first, then python on PATH);
#   2. creates .venv in the project folder (kept if it already exists);
#   3. installs TransmutIQ with its development extras (pip install -e ".[dev]");
#   4. creates .env from .env.example if .env does not exist (no key is written; demo mode needs none);
#   5. builds the offline demo warehouse (python scripts\run_demo.py) unless -SkipDemo is given;
#   6. reports the optional system tools (Graphviz, Tesseract) - both are optional.
# It never installs system software, never asks for an API key and never contacts Groq.

param(
    [string]$Python = "",
    [switch]$SkipDemo
)

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
Write-Host "TransmutIQ setup in $(Get-Location)" -ForegroundColor Cyan

function Find-Python {
    param([string]$Version)
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        if ($Version) { $candidates += ,@("py", "-$Version") } else { $candidates += ,@("py", "-3.13"); $candidates += ,@("py", "-3.11") }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += ,@("python") }
    foreach ($c in $candidates) {
        $exe = $c[0]; $rest = @($c | Select-Object -Skip 1)
        try {
            $v = & $exe @rest -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v) {
                $parts = $v.Trim().Split(".")
                if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11) { return ,$c }
            }
        } catch { }
    }
    return $null
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    $py = Find-Python -Version $Python
    if (-not $py) { throw "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ and re-run." }
    $exe = $py[0]; $rest = @($py | Select-Object -Skip 1)
    Write-Host "Creating .venv with: $($py -join ' ')"
    & $exe @rest -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Creating the virtual environment failed." }
} else {
    Write-Host ".venv already exists - reusing it."
}

$venvPy = ".venv\Scripts\python.exe"
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -e ".[dev]"
if ($LASTEXITCODE -ne 0) { throw "Installing the dependencies failed." }

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (LLM_MODE=auto: mock unless you add your own GROQ_API_KEY)."
}

if (-not $SkipDemo) {
    & $venvPy scripts\run_demo.py
    if ($LASTEXITCODE -ne 0) { throw "Building the demo warehouse failed - see the messages above." }
}

Write-Host ""
Write-Host "Optional system tools:" -ForegroundColor Cyan
if (Get-Command dot -ErrorAction SilentlyContinue) { Write-Host "  Graphviz (dot): found" } else { Write-Host "  Graphviz (dot): not found - process maps fall back to DOT sources (winget install graphviz)" }
if (Get-Command tesseract -ErrorAction SilentlyContinue) { Write-Host "  Tesseract OCR: found" } else { Write-Host "  Tesseract OCR: not found - scanned invoices are reported as needing OCR (see README)" }
Write-Host ""
Write-Host "Setup complete. Start the app:  scripts\run_app.bat   Run the tests:  scripts\run_tests.bat" -ForegroundColor Green
