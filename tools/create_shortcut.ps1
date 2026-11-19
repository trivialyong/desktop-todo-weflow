param([switch]$Install, [switch]$RepairPinned)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$executable = Join-Path $projectRoot '桌面日程.exe'
if (-not (Test-Path -LiteralPath $executable)) {
    throw '请先运行 tools/build_app.ps1 生成应用。'
}
$shellObject = New-Object -ComObject WScript.Shell
$shortcutPaths = @((Join-Path $projectRoot '悬浮便签.lnk'))
if ($Install) {
    $shortcutPaths += Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '桌面日程.lnk'
    $shortcutPaths += Join-Path ([Environment]::GetFolderPath('Programs')) '桌面日程.lnk'
}
if ($RepairPinned) {
    $oldPin = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\Python.lnk'
    if (Test-Path -LiteralPath $oldPin) {
        $pin = $shellObject.CreateShortcut($oldPin)
        if (($pin.TargetPath -like '*\pythonw.exe') -and (-not $pin.Arguments)) {
            $backup = Join-Path $projectRoot '.test-data\old-taskbar-python.lnk'
            if (-not (Test-Path -LiteralPath $backup)) { Copy-Item -LiteralPath $oldPin -Destination $backup }
            $shortcutPaths += $oldPin
        }
    }
}
$templatePath = Join-Path $projectRoot '悬浮便签.lnk'
foreach ($shortcutPath in $shortcutPaths) {
    if ($shortcutPath -ne $templatePath) {
        # Preserve the already-written AppUserModelID when installing elsewhere.
        Copy-Item -LiteralPath $templatePath -Destination $shortcutPath -Force
        Write-Output ('Created ' + $shortcutPath)
        continue
    }
    $shortcut = $shellObject.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $executable
    $shortcut.Arguments = ''
    $shortcut.WorkingDirectory = $projectRoot
    $iconPath = Join-Path $projectRoot 'assets\app-rounded.ico'
    $shortcut.IconLocation = $(if (Test-Path -LiteralPath $iconPath) { $iconPath } else { $executable }) + ',0'
    $shortcut.Description = '悬浮便签 · 桌面日程'
    $shortcut.WindowStyle = 1
    $shortcut.Save()
    & (Join-Path $projectRoot '.runtime\python.exe') (Join-Path $projectRoot 'windows_app.py') --shortcut $shortcutPath
    if ($LASTEXITCODE -ne 0) { throw ('快捷方式属性写入失败：' + $shortcutPath) }
    Write-Output ('Created ' + $shortcutPath)
}
