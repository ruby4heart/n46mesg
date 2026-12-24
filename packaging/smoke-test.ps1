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

$run = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$exe = Join-Path $program "sakamichimsg.exe"
function Get-Startup { (Get-ItemProperty -Path $run -ErrorAction SilentlyContinue).sakamichimsg }
function Get-Running { @(Get-Process sakamichimsg -ErrorAction SilentlyContinue) }
if ((Get-Startup) -ne "`"$exe`" --minimized") { throw "The setup program registered this start: $(Get-Startup)" }

# The way Windows starts it after signing in: a tray icon and nothing else.
$app = Start-Process $exe "--minimized" -PassThru
try {
    Wait-Until { (Test-Path $log) -and (Select-String -Quiet -SimpleMatch "http://127.0.0.1:" $log) } 60 "The background did not start"
    Start-Sleep -Seconds 8
    $app.Refresh()
    if ($app.HasExited) { throw "The background ended with exit code $($app.ExitCode)" }
    if ((Get-Running).Count -ne 1) { throw "Starting with Windows opened a window" }
    $cpu = $app.TotalProcessorTime.TotalSeconds
    Start-Sleep -Seconds 10
    $app.Refresh()
    Write-Host ("Background: {0:N0} MB private, {1:N0} MB working set, {2:N2} s of processor time in 10 s, priority {3}" -f ($app.PrivateMemorySize64 / 1MB), ($app.WorkingSet64 / 1MB), ($app.TotalProcessorTime.TotalSeconds - $cpu), $app.PriorityClass)
    if ($app.PriorityClass -ne "BelowNormal") { throw "The background does not give way to other programs" }

    # Opening the program again shows the window of the copy that is running.
    $second = Start-Process $exe -PassThru -Wait
    if ($second.ExitCode -ne 0) { throw "The second start failed with exit code $($second.ExitCode)" }
    # Only the page's own script asks for this, so the window has shown and run it.
    Wait-Until { Select-String -Quiet -SimpleMatch "GET /api/library " $log } 90 "The window did not load the page"
    Start-Sleep -Seconds 5
    $window = Get-Running | Where-Object Id -ne $app.Id
    if (-not $window) { throw "There is no window" }
    Write-Host "Window: '$($window.MainWindowTitle)'"
    $app.Refresh()
    if ($app.PriorityClass -ne "Normal") { throw "The open window is slowed down" }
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
    # Closing the window frees its memory but keeps the background.
    if ($window) {
        $null = $window.CloseMainWindow()
        try { Wait-Until { $window.Refresh(); $window.HasExited } 20 "The window did not close" } catch { $problem = $_ }
        $app.Refresh()
        if ($app.HasExited) { $problem = "Closing the window ended the background" }
        elseif (-not $problem) {
            $reopened = Get-Date
            $null = Start-Process $exe -PassThru -Wait
            try {
                Wait-Until { (Get-Running | Where-Object Id -ne $app.Id).MainWindowTitle } 30 "The window did not open again"
                # The log notes every request only once, so look for the process that shows the page.
                Wait-Until {
                    Get-CimInstance Win32_Process -Filter "Name = 'msedgewebview2.exe'" |
                        Where-Object { $_.CommandLine -match "--type=renderer" -and $_.CreationDate -gt $reopened }
                } 60 "The window that opened again shows no page"
                # An end in the middle of starting would be logged as a problem.
                Start-Sleep -Seconds 5
            } catch { $problem = $_ }
        }
    }
    if (Test-Path $log) { Get-Content -Encoding utf8 $log | Write-Host }
    Stop-Process -InputObject $app -Force -ErrorAction SilentlyContinue
}
if ($problem) { throw $problem }
$reported = Select-String "WebView2 initialization failed|Traceback|无法" $log -Encoding utf8 -Context 0, 12
if ($reported) { $reported | Out-String | Write-Host; throw "The program reported a problem" }

# The window has to go away with the background, even if that crashed.
Wait-Until { (Get-Running).Count -eq 0 } 20 "The window stayed without its background"

# What a portable copy of an earlier version has left in its own folder is found and brought here.
$old = Join-Path $env:USERPROFILE "Downloads\sakamichimsg-old\sakamichimsg"
$null = New-Item -ItemType Directory (Split-Path $old)
# The web view lets go of its files a little later.
Wait-Until { try { Move-Item $data $old -ErrorAction Stop; $true } catch { $false } } 30 "The data folder is still in use"
Remove-Item (Join-Path $old "state\old-data.json") -ErrorAction SilentlyContinue  # there once it has looked
$member = Join-Path $old "downloads\nogizaka\group-901"
$null = New-Item -ItemType Directory (Join-Path $member "metadata"), (Join-Path $member "media")
[IO.File]::WriteAllText((Join-Path $member "group.json"), '{"id": 901, "name": "Test"}')
[IO.File]::WriteAllText((Join-Path $member "metadata\1.json"), '{"id": 1, "type": "picture", "text": "hello", "published_at": "2026-01-02T03:04:05Z"}')
[IO.File]::WriteAllText((Join-Path $member "media\1_file.jpg"), "picture")
$profileMark = Join-Path $old "state\webview\EBWebView\Default\Local Storage\brought.txt"
[IO.File]::WriteAllText($profileMark, "the look and the nickname")
$site = "http://127.0.0.1:5173"
function Get-Old { try { Invoke-RestMethod "$site/api/old-data" } catch { $null } }
$first = Start-Process $exe -PassThru
try {
    Wait-Until { (Get-Old).offered -gt 0 } 90 "The data of the earlier version was not found"
    $found = (Get-Old).places | Where-Object wanted
    Write-Host "Found: $($found | ConvertTo-Json -Compress)"
    Wait-Until { (Get-Running).Count -ge 2 } 30 "The window did not open"
    $null = Invoke-RestMethod "$site/api/old-data/bring" -Method Post -ContentType "application/json" -Body (@{ places = @($found.id) } | ConvertTo-Json)
    Wait-Until { $first.Refresh(); $first.HasExited } 90 "The program did not make way for a new start"
    Wait-Until { try { (Invoke-RestMethod "$site/api/library").members.count -eq 1 } catch { $false } } 60 "The messages did not arrive"
    Wait-Until { (Get-Running).Count -ge 2 -and ((Get-Running) | Where-Object MainWindowTitle) } 60 "The window did not come back"
    if (-not (Test-Path (Join-Path $data "state\webview\EBWebView\Default\Local Storage\brought.txt"))) { throw "The profile of the window was not brought" }
    if (-not (Test-Path (Join-Path $member "metadata\1.json"))) { throw "The old folder was changed" }
    $links = @(fsutil hardlink list (Join-Path $data "downloads\nogizaka\group-901\media\1_file.jpg"))
    if ($links.Count -ne 2) { throw "The picture takes up its room twice: $links" }
    Start-Sleep -Seconds 5
} finally {
    if (Test-Path $log) { Get-Content -Encoding utf8 $log | Write-Host }
    Get-Running | Stop-Process -Force -ErrorAction SilentlyContinue
}
$reported = Select-String "WebView2 initialization failed|Traceback|无法|没有带过来" $log -Encoding utf8 -Context 0, 12
if ($reported) { $reported | Out-String | Write-Host; throw "Bringing the old data reported a problem" }
Wait-Until { (Get-Running).Count -eq 0 } 20 "The program did not end"
Remove-Item -Recurse -Force (Split-Path $old)
$speech = New-Item -ItemType Directory (Join-Path $data "speech")
Set-Content (Join-Path $speech "model.onnx") "downloaded"
Start-Process (Join-Path $program "uninstall.exe") "/S" -Wait
Wait-Until { -not (Test-Path $program) } 30 "The program was not uninstalled"
if (Get-Startup) { throw "The program would still start with Windows" }
if (-not (Test-Path $log)) { throw "Uninstalling removed the user's data" }
if (Test-Path $speech) { throw "Uninstalling left the speech recognition behind" }
Write-Host "Installed, opened and uninstalled."
