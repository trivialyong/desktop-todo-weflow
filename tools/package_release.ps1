param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')]
    [string]$Version,
    [Parameter(Mandatory = $true)]
    [string]$PythonPath
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$releaseRoot = Join-Path $projectRoot 'release'
$packageName = "DesktopTodo-$Version-win-x64"
$stage = Join-Path $releaseRoot $packageName
$archive = Join-Path $releaseRoot "$packageName.zip"

$files = @(
    'app.py',
    'api.py',
    'agent_client.py',
    'desktop.py',
    'image_data.py',
    'start.pyw',
    'store.py',
    'sync_secrets.py',
    'sync_ui.py',
    'wechat_sync.py',
    'weflow_source.py',
    'windows_app.py',
    'StartDesktopTodo.bat',
    'README.md',
    'API.md',
    'AGENT_SETUP.md',
    'LICENSE',
    'CHANGELOG.md',
    'SECURITY.md'
)
$folders = @('assets', 'examples', '.deps')
foreach ($relativePath in @($files + $folders)) {
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot $relativePath))) {
        throw "缺少发行所需文件：$relativePath。请先安装界面依赖或恢复源文件。"
    }
}
if (-not (Test-Path -LiteralPath $PythonPath)) { throw "Python 不存在：$PythonPath" }

New-Item -ItemType Directory -Force -Path $releaseRoot | Out-Null
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive -Force }
New-Item -ItemType Directory -Path $stage | Out-Null

foreach ($relativePath in $files) {
    Copy-Item -LiteralPath (Join-Path $projectRoot $relativePath) -Destination (Join-Path $stage $relativePath) -Force
}
foreach ($relativePath in $folders) {
    Copy-Item -LiteralPath (Join-Path $projectRoot $relativePath) -Destination (Join-Path $stage $relativePath) -Recurse -Force
}

# Build runtime and launcher in the staging directory so packaging never changes
# the currently running desktop application or its local portable runtime.
& (Join-Path $PSScriptRoot 'build_app.ps1') -PythonPath $PythonPath -OutputRoot $stage -SkipShortcut -ExecutableName 'DesktopTodo.exe'
if ($LASTEXITCODE -ne 0) { throw '发行版应用构建失败。' }

New-Item -ItemType Directory -Path (Join-Path $stage 'data') | Out-Null
Set-Content -LiteralPath (Join-Path $stage 'data\.gitkeep') -Value '# Local application data is created here and is never included in a release.' -Encoding utf8

& tar.exe -a -c -f $archive -C $releaseRoot $packageName
if ($LASTEXITCODE -ne 0) { throw '发行压缩包生成失败。' }
if (-not (Test-Path -LiteralPath $archive)) { throw '发行压缩包生成失败。' }

$content = Get-ChildItem -LiteralPath $stage -Recurse -Force | ForEach-Object { $_.FullName.Substring($stage.Length).TrimStart('\') }
$forbidden = @('config.json', 'tasks.sqlite3', 'deepseek-key.bin', 'app.log')
foreach ($name in $forbidden) {
    if ($content -contains ("data\$name")) { throw "发行包意外包含本机数据：data\$name" }
}

Write-Output "Created $archive"
