# TransmutIQ - one-time (and safely repeatable) Windows setup (PowerShell 5.1+ or PowerShell 7).
# Usage, from any folder:
#     powershell -ExecutionPolicy Bypass -File <path-to-repo>\scripts\setup_windows.ps1
#     powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 -Python 3.13
#     powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 -SkipDemo
#     powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 -RebuildDemo
#
# What it does:
#   1. finds Python 3.11+ (py launcher first, then python on PATH) and prints the version it uses;
#   2. creates .venv in the project folder (an existing .venv is reused, never deleted);
#   3. installs TransmutIQ with its development extras (pip install -e ".[dev]"); re-running only updates;
#   4. creates .env from .env.example ONLY if .env does not exist (an existing .env and its keys are never touched);
#   5. builds the offline demo warehouse (python scripts\run_demo.py) ONLY if data\transmutiq.duckdb does not exist,
#      so re-running setup never wipes saved simulation runs or human reviews. -RebuildDemo forces a rebuild
#      (run_demo.py first copies the old warehouse to data\backups\). -SkipDemo skips the build entirely;
#   6. reports the optional system tools (Graphviz, Tesseract) - both are optional.
# It never installs system software, never asks for or prints an API key and never contacts Groq.
# Exit code: 0 on success, 1 on any failure (the failing step and a recovery hint are printed).

param(
    [string]$Python = "",
    [switch]$SkipDemo,
    [switch]$RebuildDemo
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root
Write-Host "TransmutIQ setup in $Root" -ForegroundColor Cyan

function Fail([string]$Message, [string]$Hint) {
    Write-Host ""
    Write-Host "SETUP FAILED: $Message" -ForegroundColor Red
    if ($Hint) { Write-Host "How to recover: $Hint" -ForegroundColor Yellow }
    Write-Host "Full recovery steps: docs\guides\WINDOWS_INSTALLATION.md (section 'Recovery')." -ForegroundColor Yellow
    exit 1
}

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
            $v = & $exe @rest -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v) {
                $parts = $v.Trim().Split(".")
                $ok = [int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11
                if ($Version) { $ok = $ok -and ("$($parts[0]).$($parts[1])" -eq $Version) }
                if ($ok) { return ,($c + @($v.Trim())) }
            }
        } catch { }
    }
    return $null
}

# 1-2. Python and virtual environment
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    $py = Find-Python -Version $Python
    if (-not $py) {
        Fail "Python 3.11 or newer was not found$(if ($Python) { " (requested $Python)" })." `
             "Install Python 3.11 or 3.13 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH' / 'py launcher'), open a new PowerShell and re-run."
    }
    $version = $py[-1]; $exe = $py[0]; $rest = @($py | Select-Object -Skip 1 | Select-Object -SkipLast 1)
    Write-Host "Using Python $version ($($py[0..($py.Count-2)] -join ' '))"
    & $exe @rest -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) {
        Fail "Creating the virtual environment failed." "Delete the .venv folder if it exists and re-run setup."
    }
} else {
    Write-Host ".venv already exists - reusing it (Python $(& $venvPy -c "import platform; print(platform.python_version())"))."
}

# 3. Dependencies (idempotent)
& $venvPy -m pip install --upgrade pip --disable-pip-version-check | Out-Host
& $venvPy -m pip install -e ".[dev]" --disable-pip-version-check | Out-Host
if ($LASTEXITCODE -ne 0) {
    Fail "Installing the dependencies failed." "Check the internet connection (pip needs PyPI once), then re-run. If .venv is broken: Remove-Item -Recurse -Force .venv and re-run."
}
& $venvPy -m pip check | Out-Host

# 4. .env (never overwritten)
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (LLM_MODE=auto: deterministic mock unless you add your own GROQ_API_KEY)."
} else {
    Write-Host ".env already exists - left unchanged."
}

# 5. Demo warehouse (never wiped by a plain re-run)
$db = Join-Path $Root "data\transmutiq.duckdb"
if ($SkipDemo) {
    Write-Host "Skipping the demo build (-SkipDemo)."
} elseif ((Test-Path $db) -and -not $RebuildDemo) {
    Write-Host "Demo warehouse already exists ($db) - kept. Use -RebuildDemo to rebuild it (a backup is made first)."
} else {
    & $venvPy scripts\run_demo.py
    if ($LASTEXITCODE -ne 0) {
        Fail "Building the demo warehouse failed - see the step named above." "Re-run: .venv\Scripts\python.exe scripts\run_demo.py. If the database is locked, close any running TransmutIQ app first (Ctrl+C in its window)."
    }
}

# 6. Optional tools
Write-Host ""
Write-Host "Optional system tools:" -ForegroundColor Cyan
if (Get-Command dot -ErrorAction SilentlyContinue) { Write-Host "  Graphviz (dot): found" } else { Write-Host "  Graphviz (dot): not found - process maps fall back to DOT sources (winget install graphviz)" }
if (Get-Command tesseract -ErrorAction SilentlyContinue) { Write-Host "  Tesseract OCR: found" } else { Write-Host "  Tesseract OCR: not found - scanned invoices are reported as needing OCR (see README)" }
Write-Host ""
Write-Host "Setup complete. Start the app:  scripts\run_app.bat   Run the tests:  scripts\run_tests.bat" -ForegroundColor Green
exit 0
