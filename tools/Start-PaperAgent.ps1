$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

function Import-DotEnv {
    param([string]$Path = ".\.env")
    if (-not (Test-Path -LiteralPath $Path)) { return }
    foreach ($line in (Get-Content -LiteralPath $Path -Encoding UTF8)) {
        $trimmed = $line.Trim()
        if ([string]::IsNullOrWhiteSpace($trimmed) -or $trimmed.StartsWith("#")) { continue }
        $idx = $trimmed.IndexOf("=")
        if ($idx -lt 1) { continue }
        $name = $trimmed.Substring(0, $idx).Trim()
        $value = $trimmed.Substring($idx + 1).Trim().Trim('"').Trim("'")
        if ($name -match '^[A-Za-z_][A-Za-z0-9_]*$' -and -not [Environment]::GetEnvironmentVariable($name, "Process")) {
            [Environment]::SetEnvironmentVariable($name, $value, "Process")
        }
    }
}

$projectPath = Split-Path -Parent $PSScriptRoot
$env:Path = (Join-Path $projectPath ".venv\Scripts") + [System.IO.Path]::PathSeparator + $env:Path

if (-not (Get-Command wt -ErrorAction SilentlyContinue)) {
    throw "Windows Terminal command 'wt' was not found."
}

Import-DotEnv -Path (Join-Path $projectPath ".env")
$psExe = (Get-Command powershell.exe -ErrorAction Stop).Source
$logNames = @("gemini_live.log", "translator_live.log", "notion_live.log")
foreach ($logName in $logNames) {
    $logPath = Join-Path $projectPath ("logs\" + $logName)
    $logDir = Split-Path -Parent $logPath
    if (-not (Test-Path -LiteralPath $logDir)) {
        New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    }
    [System.IO.File]::WriteAllText($logPath, "", [System.Text.UTF8Encoding]::new($false))
}

$wtArgs = @(
    "-w", "new",
    "new-tab", "-d", $projectPath, "--title", "Claude", $psExe, "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ".\tools\Run-Orchestrator.ps1",
    ";",
    "split-pane", "-d", $projectPath, "-V", "--title", "PDF Extractor", $psExe, "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ".\tools\Watch-Log.ps1", "-LogPath", ".\logs\gemini_live.log", "-Title", "PDF Extractor",
    ";",
    "move-focus", "left",
    ";",
    "split-pane", "-d", $projectPath, "-H", "--title", "Antigravity Translator", $psExe, "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ".\tools\Watch-Log.ps1", "-LogPath", ".\logs\translator_live.log", "-Title", "Antigravity Translator",
    ";",
    "move-focus", "right",
    ";",
    "split-pane", "-d", $projectPath, "-H", "--title", "Notion Publisher", $psExe, "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ".\tools\Watch-Log.ps1", "-LogPath", ".\logs\notion_live.log", "-Title", "Notion Publisher"
)

& wt @wtArgs
