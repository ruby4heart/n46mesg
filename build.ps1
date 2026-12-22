# Builds dist\sakamichimsg\sakamichimsg.exe and a ZIP of the whole program.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program $Arguments failed with exit code $LASTEXITCODE" }
}

$python = if (Get-Command py.exe -ErrorAction SilentlyContinue) { "py.exe" } else { "python.exe" }
Invoke-Checked $python @("-m", "venv", "build\venv")
$venvPython = Join-Path $PSScriptRoot "build\venv\Scripts\python.exe"
Invoke-Checked $venvPython @("-m", "pip", "install", "--quiet", "-r", "requirements.txt", "pyinstaller>=6.10,<7")
Invoke-Checked $venvPython @("-m", "PyInstaller", "--noconfirm", "sakamichimsg.spec")

$output = Join-Path $PSScriptRoot "dist\sakamichimsg"
Copy-Item -Path "README.md", "config.local.example.json", "*-startup-task.*" -Destination $output
Compress-Archive -Path $output -DestinationPath "dist\sakamichimsg-windows.zip" -Force
Write-Host "Built $output\sakamichimsg.exe and dist\sakamichimsg-windows.zip"
