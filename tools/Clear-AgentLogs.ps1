$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$projectPath = Split-Path -Parent $PSScriptRoot
$logNames = @(
    "gemini_live.log",
    "gemini_debug.log",
    "gemini_error.log",
    "translator_live.log",
    "notion_live.log"
)

foreach ($logName in $logNames) {
    $logPath = Join-Path $projectPath ("logs\" + $logName)
    $logDir = Split-Path -Parent $logPath
    if (-not (Test-Path -LiteralPath $logDir)) {
        New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    }
    [System.IO.File]::WriteAllText($logPath, "", [System.Text.UTF8Encoding]::new($false))
    Write-Host "cleared $logPath"
}
