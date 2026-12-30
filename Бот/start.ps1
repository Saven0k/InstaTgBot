param([switch]$Check)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    $workspacePython = Join-Path (Split-Path -Parent $PSScriptRoot) '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $workspacePython) { $venvPython = $workspacePython }
}
if (-not (Test-Path -LiteralPath $venvPython)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать окружение Python. Нужен Python 3.11 или новее.' }
}

& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить зависимости. Проверьте подключение к интернету.' }

if ($Check) {
    & $venvPython -m instatgbot --check
    exit $LASTEXITCODE
}

$envPath = Join-Path $PSScriptRoot '.env'
if (-not (Test-Path -LiteralPath $envPath)) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '.env.example') -Destination $envPath
    Write-Host 'Создан .env. Впишите BOT_TOKEN и ALLOWED_USER_IDS, затем запустите start.ps1 снова.'
    exit 0
}

& $venvPython -m instatgbot
exit $LASTEXITCODE
