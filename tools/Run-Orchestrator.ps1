$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$cmd = $env:ORCHESTRATOR_COMMAND
if ([string]::IsNullOrWhiteSpace($cmd)) {
    if (Get-Command claude -ErrorAction SilentlyContinue) {
        $cmd = "claude"
    } elseif (Get-Command codex -ErrorAction SilentlyContinue) {
        $cmd = "codex"
    } else {
        Write-Host "Neither claude nor codex was found on PATH." -ForegroundColor Red
        Read-Host "Press Enter to keep this pane open"
        return
    }
}

Write-Host "Starting orchestrator: $cmd" -ForegroundColor Cyan
$cmdName = [System.IO.Path]::GetFileNameWithoutExtension($cmd)
if ($cmdName -eq "claude") {
    & $cmd --permission-mode auto
} elseif ($cmdName -eq "codex") {
    & $cmd --model gpt-5.5 --sandbox danger-full-access --ask-for-approval never
} else {
    & $cmd
}
