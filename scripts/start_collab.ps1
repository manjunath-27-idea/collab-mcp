param(
    [string]$Workspace = ".",
    [int]$Port = 8765,
    [string]$Config = "",
    [string]$Backends = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { "python" }

$env:PYTHONPATH = Join-Path $RepoRoot "src"

$ArgsList = @(
    "-m", "collab_mcp.server",
    "--workspace", (Resolve-Path $Workspace).Path,
    "--transport", "streamable-http",
    "--host", "127.0.0.1",
    "--port", "$Port"
)

if ($Config) {
    $ArgsList += @("--config", $Config)
} else {
    $ArgsList += "--allow-unauthenticated"
}

if ($Backends) {
    $ArgsList += @("--backends", $Backends)
}

Write-Host "Starting collab-mcp on http://127.0.0.1:$Port/mcp"
& $PythonExe @ArgsList
