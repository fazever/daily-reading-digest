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

# 注册当前用户登录时静默自启本机收藏夹服务（无需管理员权限，且立即启动）
$PythonwExe = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonwExe)) {
    $PythonwExe = "pythonw.exe"
}
$BookmarkTaskName = "Daily-Reading-Digest-Bookmarks"
$BmAction = New-ScheduledTaskAction -Execute $PythonwExe -Argument "-m src.bookmark_server" -WorkingDirectory $ProjectDir
$BmTrigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$BmSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Days 0)
Register-ScheduledTask `
    -TaskName $BookmarkTaskName `
    -Action $BmAction `
    -Trigger $BmTrigger `
    -Settings $BmSettings `
    -Description "登录时静默启动每日伴读本机一键收藏服务 (http://127.0.0.1:8765)" `
    -Force | Out-Null
Start-ScheduledTask -TaskName $BookmarkTaskName -ErrorAction SilentlyContinue

Write-Host "已注册 Windows 定时任务 [$TaskName]（每天 $Time 自动发日报）与 [$BookmarkTaskName]（开机自启本机收藏夹服务）。"
Write-Host "如需取消，可运行: Unregister-ScheduledTask -TaskName '$TaskName','$BookmarkTaskName' -Confirm:`$false"
