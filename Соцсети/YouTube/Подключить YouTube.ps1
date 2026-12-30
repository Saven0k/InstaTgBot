$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$store = Join-Path $PSScriptRoot '.private'
$cli = Join-Path $root 'Инструменты\MCP\youtube-source\dist\index.js'
if (-not (Test-Path -LiteralPath $cli)) { throw 'YouTube MCP не установлен.' }
$node = Get-Command node -ErrorAction Stop
$major = [int]((& $node.Source --version).Trim().TrimStart('v').Split('.')[0])
if ($major -lt 22) { throw 'Для YouTube MCP нужен Node.js 22 или новее.' }
New-Item -ItemType Directory -Force -Path $store | Out-Null
if ($env:OS -eq 'Windows_NT') {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls $store /inheritance:r /grant:r "${identity}:(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось ограничить доступ к приватной папке.' }
}
$clientId = Read-Host 'Client ID из Google Cloud'
$secret = Read-Host 'Client secret из Google Cloud' -AsSecureString
if ([string]::IsNullOrWhiteSpace($clientId) -or $secret.Length -eq 0) { throw 'Нужны Client ID и Client secret.' }
$previousId = $env:YOUTUBE_CLIENT_ID
$previousSecret = $env:YOUTUBE_CLIENT_SECRET
$previousHome = $env:YOUTUBE_MCP_HOME
$ptr = [IntPtr]::Zero
try {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $env:YOUTUBE_CLIENT_ID = $clientId
    $env:YOUTUBE_CLIENT_SECRET = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    $env:YOUTUBE_MCP_HOME = $store
    & $node.Source $cli login
    if ($LASTEXITCODE -ne 0) { throw 'Авторизация не завершена. Проверьте настройки Google Cloud и повторите.' }
    do {
        $kids = (Read-Host 'Все будущие ролики через бота предназначены для детей? да/нет').Trim().ToLowerInvariant()
    } while ($kids -notin @('да', 'нет'))
    $designation = if ($kids -eq 'да') { 'true' } else { 'false' }
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $configure = Join-Path $PSScriptRoot 'Настроить бота.py'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Не найден Python в .venv.' }
    & $python $configure $designation
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось сохранить настройки YouTube в Бот/.env.' }
} finally {
    $env:YOUTUBE_CLIENT_ID = $previousId
    $env:YOUTUBE_CLIENT_SECRET = $previousSecret
    $env:YOUTUBE_MCP_HOME = $previousHome
    if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
    $secret.Dispose()
}
