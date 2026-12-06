param(
    [string]$TaskName = "Daily-Reading-Digest-Morning",
    [string]$Time = "07:30"
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BatPath = Join-Path $ProjectDir "run_digest.bat"
$BookmarkBatPath = Join-Path $ProjectDir "start_bookmarks.bat"

if (-not (Test-Path $BatPath)) {
    throw "未找到 $BatPath"
}

$Action = New-ScheduledTaskAction -Execute $BatPath -WorkingDirectory $ProjectDir
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -WakeToRun

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "每日早上自动整理热门 GitHub 项目、当日新闻与精选文章，经 DeepSeek 分析后发送至个人邮箱" `
    -Force | Out-Null

# 将本机收藏夹服务加入当前用户「启动」文件夹（无需管理员权限，登录即静默自启）
if (Test-Path $BookmarkBatPath) {
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $ShortcutPath = Join-Path $StartupDir "Daily-Reading-Digest-Bookmarks.lnk"
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $BookmarkBatPath
    $Shortcut.WorkingDirectory = $ProjectDir
    $Shortcut.WindowStyle = 7
    $Shortcut.Description = "开机静默启动每日伴读本机一键收藏服务 (http://127.0.0.1:8765)"
    $Shortcut.Save()
}

Write-Host "已注册 Windows 定时任务 [$TaskName]（每天 $Time 自动发日报），并已添加本机收藏夹服务开机自启。"
Write-Host "如需取消，可运行: Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
