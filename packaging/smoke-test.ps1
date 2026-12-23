# Installs the built program, opens it and checks that its window shows the page.
# Meant for the build server: it installs into, and uninstalls from, the current account.
$ErrorActionPreference = "Stop"
$setup = Join-Path $PSScriptRoot "..\dist\sakamichimsg-setup.exe"
$program = Join-Path $env:LOCALAPPDATA "Programs\sakamichimsg"
$data = Join-Path $env:LOCALAPPDATA "sakamichimsg"
$log = Join-Path $data "state\sakamichimsg.log"
if ((Test-Path $program) -or (Test-Path $data)) { throw "sakamichimsg is already used by this account" }

function Wait-Until([scriptblock]$Condition, [int]$Seconds, [string]$Failure) {
    $end = (Get-Date).AddSeconds($Seconds)
    while (-not (& $Condition)) {
        if ((Get-Date) -gt $end) { throw $Failure }
        Start-Sleep -Milliseconds 500
    }
}

$installer = Start-Process $setup "/S" -Wait -PassThru
if ($installer.ExitCode -ne 0) { throw "The setup program failed with exit code $($installer.ExitCode)" }

$app = Start-Process (Join-Path $program "sakamichimsg.exe") -PassThru
try {
    # Only the page's own script asks for this, so the window has shown and run it.
    Wait-Until { (Test-Path $log) -and (Select-String -Quiet -SimpleMatch "GET /api/library " $log) } 90 "The window did not load the page"
    Start-Sleep -Seconds 5
    $app.Refresh()
    if ($app.HasExited) { throw "The program ended with exit code $($app.ExitCode)" }
    Write-Host "Window: '$($app.MainWindowTitle)'"
} finally {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $bitmap = [Drawing.Bitmap]::new([Windows.Forms.Screen]::PrimaryScreen.Bounds.Width, [Windows.Forms.Screen]::PrimaryScreen.Bounds.Height)
    [Drawing.Graphics]::FromImage($bitmap).CopyFromScreen(0, 0, 0, 0, $bitmap.Size)
    $bitmap.Save((Join-Path $PSScriptRoot "..\dist\screenshot.png"))
    if ($env:RUNNER_DEBUG -eq "1") {
        # Lets the picture be read from the log where artifacts cannot be downloaded.
        $jpeg = [IO.MemoryStream]::new()
        $bitmap.Save($jpeg, [Drawing.Imaging.ImageFormat]::Jpeg)
        [Convert]::ToBase64String($jpeg.ToArray()) -split "(.{4000})" | Where-Object { $_ } | ForEach-Object { Write-Host "JPEG:$_" }
    }
    if (Test-Path $log) { Get-Content -Encoding utf8 $log | Write-Host }
    Stop-Process -InputObject $app -Force -ErrorAction SilentlyContinue
}
if (Select-String -Quiet "WebView2 initialization failed|Traceback|无法" $log -Encoding utf8) { throw "The program reported a problem" }

$app.WaitForExit()
Start-Process (Join-Path $program "uninstall.exe") "/S" -Wait
Wait-Until { -not (Test-Path $program) } 30 "The program was not uninstalled"
if (-not (Test-Path $log)) { throw "Uninstalling removed the user's data" }
Write-Host "Installed, opened and uninstalled."
