param(
    [string]$PythonPath,
    [string]$OutputRoot,
    [switch]$SkipShortcut,
    [string]$ExecutableName = '桌面日程.exe'
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if ($OutputRoot) {
    $outputRoot = [IO.Path]::GetFullPath($OutputRoot)
} else {
    $outputRoot = $projectRoot
}
New-Item -ItemType Directory -Force -Path $outputRoot | Out-Null
if ([IO.Path]::GetFileName($ExecutableName) -ne $ExecutableName -or -not $ExecutableName.EndsWith('.exe', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'ExecutableName 必须是当前目录下的 .exe 文件名。'
}

if (-not $PythonPath) {
    $command = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $command) { throw '请传入可用的 Python：-PythonPath <python.exe 的完整路径>' }
    $PythonPath = $command.Source
}

& $PythonPath (Join-Path $PSScriptRoot 'build_icon.py')
if ($LASTEXITCODE -ne 0) { throw '图标生成失败' }

$runtimeRoot = ([IO.Path]::GetFullPath((Join-Path $outputRoot '.runtime'))).TrimEnd('\') + '\'
$resolvedPython = [IO.Path]::GetFullPath($PythonPath)
if ($resolvedPython.StartsWith($runtimeRoot, [StringComparison]::OrdinalIgnoreCase)) {
    # The running interpreter keeps its DLLs locked on Windows. Reuse the existing
    # portable runtime instead of copying over the process that is executing us.
    Write-Warning '当前 Python 位于目标 .runtime；跳过运行环境重打包并复用现有运行时。请使用系统 Python 生成全新运行时。'
} else {
    & $PythonPath (Join-Path $PSScriptRoot 'bundle_runtime.py') --target (Join-Path $outputRoot '.runtime')
    if ($LASTEXITCODE -ne 0) { throw '运行环境打包失败' }
}

$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$executable = Join-Path $outputRoot $ExecutableName
$icon = Join-Path $outputRoot 'assets\app.ico'
if (-not (Test-Path -LiteralPath $icon)) { $icon = Join-Path $projectRoot 'assets\app.ico' }
& $compiler /nologo /target:winexe /platform:x64 /reference:System.Windows.Forms.dll ("/win32icon:" + $icon) ("/out:" + $executable) (Join-Path $PSScriptRoot 'AppLauncher.cs')
if ($LASTEXITCODE -ne 0) { throw '应用入口生成失败' }

if (-not $SkipShortcut -and ([IO.Path]::GetFullPath($outputRoot) -eq [IO.Path]::GetFullPath($projectRoot))) {
    & (Join-Path $PSScriptRoot 'create_shortcut.ps1')
}

Write-Output ('Built ' + $executable)
