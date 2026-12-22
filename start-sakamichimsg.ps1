param(
    [ValidateRange(1, 65535)]
    [int]$Port = 5173,
    [switch]$NoOpen
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$root = (Resolve-Path -LiteralPath $PSScriptRoot).Path
$url = "http://127.0.0.1:$Port/"
Set-Location -LiteralPath $root

try {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
    if ($response.StatusCode -eq 200) {
        Write-Host "sakamichimsg is already running. Opening the dashboard..." -ForegroundColor Green
        if (-not $NoOpen) {
            Start-Process $url
        }
        exit 0
    }
} catch {
    # No healthy local instance is running; continue with normal startup.
}

$exe = Join-Path $root "sakamichimsg.exe"
$server = Join-Path $root "server.py"
$arguments = @("--host", "127.0.0.1", "--port", $Port, "--watch")
if (-not $NoOpen) {
    $arguments += "--open"
}

try {
    if (Test-Path -LiteralPath $exe) {
        & $exe @arguments
        exit $LASTEXITCODE
    }

    if (-not (Test-Path -LiteralPath $server)) {
        throw "sakamichimsg.exe and server.py were not found. Extract the complete package again."
    }

    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        & $py.Source -3 $server @arguments
        exit $LASTEXITCODE
    }

    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) {
        & $python.Source $server @arguments
        exit $LASTEXITCODE
    }

    throw "Python 3 was not found. Use the complete package containing sakamichimsg.exe."
} catch {
    Write-Host "Startup failed: $($_.Exception.Message)" -ForegroundColor Red
    exit 2
}
