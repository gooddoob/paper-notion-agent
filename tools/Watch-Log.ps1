param(
    [Parameter(Mandatory = $true)]
    [string]$LogPath,
    [string]$Title = "Log"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$dir = Split-Path -Parent $LogPath
if ($dir -and -not (Test-Path -LiteralPath $dir)) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}
if (-not (Test-Path -LiteralPath $LogPath)) {
    [System.IO.File]::WriteAllText((Join-Path (Resolve-Path -LiteralPath $dir).Path (Split-Path -Leaf $LogPath)), "", [System.Text.UTF8Encoding]::new($false))
}

Write-Host "Watching $Title - $LogPath"
Get-Content -LiteralPath $LogPath -Encoding UTF8 -Wait
