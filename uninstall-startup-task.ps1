$ErrorActionPreference = "Stop"
$taskName = "sakamichimsg-background-watcher"
$shortcutPath = Join-Path ([Environment]::GetFolderPath("Startup")) "$taskName.lnk"
$removed = $false

try {
    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
        Write-Host "已删除开机任务：$taskName" -ForegroundColor Green
        $removed = $true
    }
} catch {
    Write-Warning "当前账户无权删除任务计划，请以管理员身份重试。"
}

# 1.3 起改用这个注册表项，也可以在“设置 → 接收消息”里关闭。
$runKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
if (Get-ItemProperty -Path $runKey -Name "sakamichimsg" -ErrorAction SilentlyContinue) {
    Remove-ItemProperty -Path $runKey -Name "sakamichimsg"
    Write-Host "已删除登录自启动项：sakamichimsg" -ForegroundColor Green
    $removed = $true
}

if (Test-Path -LiteralPath $shortcutPath) {
    Remove-Item -LiteralPath $shortcutPath -Force
    Write-Host "已删除登录自启动项：$shortcutPath" -ForegroundColor Green
    $removed = $true
}

if (-not $removed) {
    Write-Host "没有找到 sakamichimsg 自启动项。"
}
