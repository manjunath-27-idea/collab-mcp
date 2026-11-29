param(
    [string]$Workspace = ".",
    [int]$Port = 8765,
    [string]$Config = "",
    [string]$Backends = "",
    [switch]$AllowUnauthenticated
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$env:PYTHONPATH = Join-Path $RepoRoot "src"

if (-not $Config -and -not $AllowUnauthenticated) {
    Write-Error "Provide -Config <path\to\clients.json> (recommended), or pass -AllowUnauthenticated for local dev only."
    exit 1
}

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

$PreflightCode = "import sys, importlib.metadata; from mcp.server.fastmcp import FastMCP; v = tuple(int(x) for x in importlib.metadata.version('mcp').split('.')[:2]); sys.exit(0 if sys.version_info >= (3, 11) and (1, 2) <= v < (2, 0) else 1)"

function Test-CollabPython([string]$PyExe) {
    & $PyExe -c $PreflightCode 2>$null
    return ($LASTEXITCODE -eq 0)
}

Write-Host "Starting collab-mcp on http://127.0.0.1:$Port/mcp"

if (Test-Path $VenvPython) {
    if (-not (Test-CollabPython $VenvPython)) {
        Write-Error "Existing .venv is broken or has incompatible mcp (requires Python 3.11+ and mcp>=1.2.0,<2). Repair: Remove-Item -Recurse -Force '$RepoRoot\.venv'; python -m venv '$RepoRoot\.venv'; & '$VenvPython' -m pip install -e '$RepoRoot'"
        exit 1
    }
    & $VenvPython -m collab_mcp.server @CommonArgs
    exit $LASTEXITCODE
}

if (Get-Command uv -ErrorAction SilentlyContinue) {
    & uv run --project $RepoRoot collab-mcp @CommonArgs
    exit $LASTEXITCODE
}

$PythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCmd -or -not (Test-CollabPython $PythonCmd.Source)) {
    Write-Error "Python 3.11+ with mcp>=1.2.0,<2 ('pip install -e .') or 'uv' is required. See README.md."
    exit 1
}

& $PythonCmd.Source -m collab_mcp.server @CommonArgs
