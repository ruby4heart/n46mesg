# Builds the portable ZIP and, where NSIS is installed, the setup program.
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
Copy-Item -Path "README.md", "config.local.example.json" -Destination $output

$makensis = (Get-Command makensis.exe -ErrorAction SilentlyContinue).Source
if (-not $makensis) {
    $makensis = @($env:ProgramFiles, ${env:ProgramFiles(x86)}) |
        ForEach-Object { Join-Path $_ "NSIS\makensis.exe" } |
        Where-Object { Test-Path -LiteralPath $_ } |
        Select-Object -First 1
}
if ($makensis) {
    $version = [regex]::Match((Get-Content -Raw server.py), 'APP_VERSION = "([\d.]+)"').Groups[1].Value
    $setup = Join-Path $PSScriptRoot "dist\sakamichimsg-setup.exe"
    Invoke-Checked $makensis @(
        "/INPUTCHARSET", "UTF8", "/DVERSION=$version", "/DSOURCE=$output", "/DOUTPUT=$setup",
        "packaging\installer.nsi"
    )
    Write-Host "Built $setup"
} else {
    Write-Host "NSIS was not found, so no setup program was built."
}

# The setup program offers the automatic start itself.
Copy-Item -Path "*-startup-task.*" -Destination $output
Compress-Archive -Path $output -DestinationPath "dist\sakamichimsg-windows.zip" -Force
Write-Host "Built dist\sakamichimsg-windows.zip"
