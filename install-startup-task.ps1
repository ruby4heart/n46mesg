$ErrorActionPreference = "Stop"

$startupName = "sakamichimsg-background-watcher"
$root = (Resolve-Path -LiteralPath $PSScriptRoot).Path
$exe = Join-Path $root "sakamichimsg.exe"
$desktop = Join-Path $root "desktop.py"
$startupDirectory = [Environment]::GetFolderPath("Startup")

if (-not $startupDirectory) {
    throw "无法定位当前用户的 Windows 启动文件夹"
}
if (-not (Test-Path -LiteralPath $exe) -and -not (Test-Path -LiteralPath $desktop)) {
    throw "找不到 sakamichimsg.exe 或 desktop.py"
}
if (-not (Test-Path -LiteralPath $startupDirectory)) {
    New-Item -ItemType Directory -Path $startupDirectory -Force | Out-Null
}

$shortcutPath = Join-Path $startupDirectory "$startupName.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
if (Test-Path -LiteralPath $exe) {
    $shortcut.TargetPath = $exe
    $shortcut.Arguments = "--minimized"
} else {
    $shortcut.TargetPath = (Get-Command pyw.exe, pythonw.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source
    if (-not $shortcut.TargetPath) { throw "找不到 Python 3" }
    $shortcut.Arguments = ('"{0}" --minimized' -f $desktop)
}
$shortcut.WorkingDirectory = $root
$shortcut.WindowStyle = 7
$shortcut.Description = "登录 Windows 后启动 sakamichimsg 后台抓取"
$shortcut.Save()

if (-not (Test-Path -LiteralPath $shortcutPath)) {
    throw "Windows 登录自启动项创建失败"
}

Write-Host "已创建登录自启动项：$shortcutPath" -ForegroundColor Green
Write-Host "任务会在当前用户下次登录 Windows 时自动启动。"
