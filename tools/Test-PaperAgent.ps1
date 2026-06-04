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

function Status {
    param([string]$Name, [bool]$Ok, [string]$Detail = "")
    $state = if ($Ok) { "OK" } else { "WARN" }
    if ($Detail) {
        Write-Host ("{0} {1} - {2}" -f $state, $Name, $Detail)
    } else {
        Write-Host ("{0} {1}" -f $state, $Name)
    }
}

Import-DotEnv

$root = Resolve-Path -LiteralPath "."
Status "project root" (Test-Path ".\tools") $root.Path

$required = @(
    ".\run_paper.py",
    ".\tools\extract_pdf_layout_ir.py",
    ".\tools\Invoke-GeminiTranslateIrChunks.ps1",
    ".\tools\publish_notion_layout.py",
    ".\tools\Start-PaperAgent.ps1",
    ".\tools\Run-Orchestrator.ps1",
    ".\tools\Watch-Log.ps1",
    ".\extractor_backends\docling_backend.py",
    ".\validator\validator.py",
    ".\.claude\agents\paper-reader.md",
    ".\.claude\agents\paper-translator.md",
    ".\.claude\agents\notion-publisher.md"
)

foreach ($path in $required) {
    Status $path (Test-Path -LiteralPath $path)
}

$geminiCommand = if ($env:GEMINI_COMMAND) { $env:GEMINI_COMMAND } else { "gemini" }
$gemini = Get-Command $geminiCommand -ErrorAction SilentlyContinue
Status "Translation CLI" ($null -ne $gemini) $geminiCommand

$orchestratorCommand = if ($env:ORCHESTRATOR_COMMAND) { $env:ORCHESTRATOR_COMMAND } else { "claude" }
$orchestrator = Get-Command $orchestratorCommand -ErrorAction SilentlyContinue
Status "Orchestrator CLI" ($null -ne $orchestrator) $orchestratorCommand

$hasNotionKey = -not [string]::IsNullOrWhiteSpace($env:NOTION_API_KEY) -and $env:NOTION_API_KEY -ne "PASTE_YOUR_NOTION_ACCESS_TOKEN_HERE"
$hasParentPage = -not [string]::IsNullOrWhiteSpace($env:NOTION_PARENT_PAGE_ID) -and $env:NOTION_PARENT_PAGE_ID -ne "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
Status "NOTION_API_KEY" $hasNotionKey "required for publishing"
Status "NOTION_PARENT_PAGE_ID" $hasParentPage "required for publishing"

if (Test-Path ".\output\paper_ir.json") {
    try {
        Get-Content ".\output\paper_ir.json" -Raw -Encoding UTF8 | ConvertFrom-Json | Out-Null
        Status "output/paper_ir.json" $true "valid JSON"
    } catch {
        Status "output/paper_ir.json" $false "invalid JSON"
    }
}

if (Test-Path ".\output\paper_translated.json") {
    try {
        Get-Content ".\output\paper_translated.json" -Raw -Encoding UTF8 | ConvertFrom-Json | Out-Null
        Status "output/paper_translated.json" $true "valid JSON"
    } catch {
        Status "output/paper_translated.json" $false "invalid JSON"
    }
}

if (Test-Path ".\output\paper_layout_ir.json") {
    try {
        Get-Content ".\output\paper_layout_ir.json" -Raw -Encoding UTF8 | ConvertFrom-Json | Out-Null
        Status "output/paper_layout_ir.json" $true "valid JSON"
    } catch {
        Status "output/paper_layout_ir.json" $false "invalid JSON"
    }
}

if (Test-Path ".\output\paper_layout_translated.json") {
    try {
        Get-Content ".\output\paper_layout_translated.json" -Raw -Encoding UTF8 | ConvertFrom-Json | Out-Null
        Status "output/paper_layout_translated.json" $true "valid JSON"
    } catch {
        Status "output/paper_layout_translated.json" $false "invalid JSON"
    }
}
