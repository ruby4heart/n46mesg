# Starts the desktop program, from the packaged exe or from source.
$ErrorActionPreference = "Stop"

try {
    $exe = Join-Path $PSScriptRoot "sakamichimsg.exe"
    if (Test-Path -LiteralPath $exe) {
        Start-Process -FilePath $exe -WorkingDirectory $PSScriptRoot
        exit 0
    }

    $python = Get-Command pyw.exe, pythonw.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $python) {
        throw "Python 3 was not found. Use the packaged version containing sakamichimsg.exe."
    }
    $desktop = Join-Path $PSScriptRoot "desktop.py"
    Start-Process -FilePath $python.Source -ArgumentList "`"$desktop`"" -WorkingDirectory $PSScriptRoot
} catch {
    Write-Host "Startup failed: $($_.Exception.Message)" -ForegroundColor Red
    exit 2
}
