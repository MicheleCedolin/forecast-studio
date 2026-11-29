# Runs the tsfstudio command of the local .venv (scripts/windows/setup_native.ps1). Examples:
#   .\scripts\windows\tsfs.ps1 doctor
#   .\scripts\windows\tsfs.ps1 estimate --dataset nn5_weekly --method theta
#   .\scripts\windows\tsfs.ps1 run --dataset nn5_weekly --method theta
#   .\scripts\windows\tsfs.ps1 app
# UTF-8 when the output goes to a pipe (Tee-Object)
$env:PYTHONUTF8 = "1"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
Set-Location (Join-Path $PSScriptRoot "..\..")
& ".\.venv\Scripts\python.exe" -m tsfstudio @args
exit $LASTEXITCODE
