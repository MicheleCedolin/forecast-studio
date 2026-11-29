# Forecast Studio (desktop edition) - set up a local Python environment to run the app from source. No administrator
# rights needed. Run (PowerShell, in the project folder):
#   powershell -ExecutionPolicy Bypass -File scripts\windows\setup_native.ps1
# Files unpacked from a zip may be blocked; if so first:  Get-ChildItem -Recurse | Unblock-File
# Then start the app with ForecastStudio.bat. The C++ engine needs the native library: cpp\build.ps1 builds it (needs
# MinGW-w64 GCC and CMake, see cpp/README.md); this script runs it when gcc and cmake are on PATH.
param(
    [switch]$SkipOptional,   # skip lightgbm (the C++ engine's three LightGBM methods then are not offered)
    [switch]$NoBuild         # do not build tsfcore.dll
)
$ErrorActionPreference = "Stop"
# UTF-8 when the output goes to a pipe (Tee-Object)
$env:PYTHONUTF8 = "1"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
Set-Location (Join-Path $PSScriptRoot "..\..")

function Step($m) { Write-Host ""; Write-Host "==> $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "ERROR: $m" -ForegroundColor Red; exit 1 }

Step "1/5 Finding Python (3.10-3.13 preferred)"
$candidates = @("py -3.12", "py -3.13", "py -3.11", "py -3.10", "python", "python3")
$chosen = $null; $fallback = $null
foreach ($c in $candidates) {
    $parts = $c.Split(" ")
    if (-not (Get-Command $parts[0] -ErrorAction SilentlyContinue)) { continue }
    $cargs = @(); if ($parts.Length -gt 1) { $cargs += $parts[1..($parts.Length - 1)] }
    $cargs += @("-c", "import sys;print('{}.{}'.format(*sys.version_info[:2]))")
    try { $ver = (& $parts[0] @cargs 2>$null) } catch { continue }
    if ($LASTEXITCODE -ne 0 -or -not $ver) { continue }
    $minor = [int]($ver.Split(".")[1]); $major = [int]($ver.Split(".")[0])
    if ($major -ne 3 -or $minor -lt 10) { continue }
    if ($minor -le 13) { $chosen = @{ cmd = $c; ver = $ver }; break }
    if (-not $fallback) { $fallback = @{ cmd = $c; ver = $ver } }
}
if (-not $chosen -and $fallback) {
    $chosen = $fallback
    Write-Host "WARNING: Python $($chosen.ver) found. Very new versions may not have wheels for every package yet." -ForegroundColor Yellow
    Write-Host "         Suggestion: type  py install 3.12  in PowerShell (no administrator rights needed), then run this script again." -ForegroundColor Yellow
}
if (-not $chosen) { Fail "Python 3.10+ not found. Send me the output of 'python --version' and 'py --list'." }
Write-Host ("Python to use: " + $chosen.cmd + "  (version " + $chosen.ver + ")")

Step "2/5 Virtual environment (.venv)"
$p0 = $chosen.cmd.Split(" ")
$margs = @(); if ($p0.Length -gt 1) { $margs += $p0[1..($p0.Length - 1)] }
# A .venv left by an earlier attempt may have another Python version; then it is created again.
if (Test-Path ".venv\Scripts\python.exe") {
    $vv = $null
    try { $vv = (& ".venv\Scripts\python.exe" -c "import sys;print('{}.{}'.format(*sys.version_info[:2]))" 2>$null) } catch { }
    if ($vv -ne $chosen.ver) {
        Write-Host ("The existing .venv uses Python " + $vv + "; creating it again with " + $chosen.ver + ".") -ForegroundColor Yellow
        Remove-Item -Recurse -Force .venv
    }
}
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $p0[0] @margs -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "The virtual environment could not be created." }
}
$py = (Resolve-Path ".venv\Scripts\python.exe").Path

Step "3/5 Core packages (numpy, scipy, pandas, openpyxl, xlsxwriter, pyyaml, pytest)"
& $py -m pip install --upgrade pip
& $py -m pip install -e ".[dev]"
if ($LASTEXITCODE -ne 0) { Fail "Core installation failed. A company network may need a proxy for PyPI; send me the error lines." }
if (-not $SkipOptional) {
    & $py -m pip install -e ".[lightgbm]"
    if ($LASTEXITCODE -ne 0) { Write-Host "WARNING: lightgbm could not be installed; the C++ engine's LightGBM methods will not be offered." -ForegroundColor Yellow }
}

Step "4/5 Native library (tsfcore.dll)"
if (Test-Path "src\tsfstudio\native\tsfcore.dll") { Write-Host "Present: src\tsfstudio\native\tsfcore.dll" }
elseif ($NoBuild) { Write-Host "Skipped (-NoBuild)." }
elseif ((Get-Command gcc -ErrorAction SilentlyContinue) -and (Get-Command cmake -ErrorAction SilentlyContinue)) {
    powershell -ExecutionPolicy Bypass -File cpp\build.ps1
    if ($LASTEXITCODE -ne 0) { Write-Host "WARNING: the build failed; see cpp/README.md." -ForegroundColor Yellow }
} else {
    Write-Host "WARNING: gcc / cmake not found. Install WinLibs MinGW-w64 (winget install BrechtSanders.WinLibs.POSIX.UCRT) and run cpp\build.ps1." -ForegroundColor Yellow
}

Step "5/5 Environment check (doctor)"
& $py -m tsfstudio doctor --data-dir data\tsf
Write-Host ""
Write-Host "Done. Start the app with ForecastStudio.bat (or .\scripts\windows\tsfs.ps1 app)." -ForegroundColor Green
