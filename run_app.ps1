# Launch the local browser UI for the LP enrichment workflow.
# If PowerShell blocks this file, run:
# Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv is required to launch this tool." -ForegroundColor Red
    Write-Host "Install uv from https://docs.astral.sh/uv/getting-started/installation/ and then run this script again."
    exit 1
}

Write-Host "Launching LP Enrichment Runner..."
Write-Host "Project folder: $ScriptDir"

$env:UV_PROJECT_ENVIRONMENT = ".venv-runner"
uv --cache-dir .uv-cache run streamlit run src/lp_enrichment/ui_app.py
exit $LASTEXITCODE
