param(
    [string]$Workspace = ".",
    [int]$Port = 8765,
    [string]$Config = "",
    [string]$Backends = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$env:PYTHONPATH = Join-Path $RepoRoot "src"

$CommonArgs = @(
    "--workspace", (Resolve-Path $Workspace).Path,
    "--transport", "streamable-http",
    "--host", "127.0.0.1",
    "--port", "$Port"
)
if ($Config) {
    $CommonArgs += @("--config", $Config)
} else {
    $CommonArgs += "--allow-unauthenticated"
}
if ($Backends) {
    $CommonArgs += @("--backends", $Backends)
}

Write-Host "Starting collab-mcp on http://127.0.0.1:$Port/mcp"

if (Test-Path $VenvPython) {
    & $VenvPython -m collab_mcp.server @CommonArgs
    exit $LASTEXITCODE
}

if (Get-Command uv -ErrorAction SilentlyContinue) {
    & uv run --project $RepoRoot collab-mcp @CommonArgs
    exit $LASTEXITCODE
}

$PythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    Write-Error "Python 3.11+ with 'pip install -e .' (or 'uv') is required. See README.md."
    exit 1
}

& $PythonCmd.Source -c "import sys, mcp; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Error "Python 3.11+ with 'mcp' installed ('pip install -e .') or 'uv' is required. See README.md."
    exit 1
}

& $PythonCmd.Source -m collab_mcp.server @CommonArgs
