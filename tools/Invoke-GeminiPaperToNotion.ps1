param(
    [string]$PdfPath = "",
    [string]$IrPath = ".\output\paper_layout_ir.json",
    [string]$TranslatedJsonPath = ".\output\paper_layout_translated.json",
    [string]$LayoutAssetsDir = ".\output\layout_assets",
    [string]$BlocksOutputPath = ".\output\notion_layout_blocks.json",
    [string]$PublishResultPath = ".\output\notion_layout_publish_result.json",
    [int]$BatchSize = 1,
    [string]$TranslateModel = "gemini-3-flash-preview",
    [switch]$DryRunOnly
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

function Write-AgentLog {
    param([string]$Path, [string]$Message)
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    $line | Tee-Object -FilePath $Path -Append
}

if ([string]::IsNullOrWhiteSpace($PdfPath)) {
    throw "PdfPath is required. Example: .\tools\Invoke-GeminiPaperToNotion.ps1 -PdfPath `"C:\Users\User1\Desktop\paper.pdf`""
}

$extractLog = ".\logs\gemini_live.log"
$notionLog = ".\logs\notion_live.log"

Write-AgentLog $extractLog "START code-based PDF extraction"
Write-AgentLog $extractLog "PDF $PdfPath"
python .\tools\extract_pdf_layout_ir.py $PdfPath --output $IrPath --output-dir $LayoutAssetsDir 2>&1 |
    Tee-Object -FilePath $extractLog -Append
if ($LASTEXITCODE -ne 0) {
    Write-AgentLog $extractLog "ERROR extraction failed"
    exit $LASTEXITCODE
}
Write-AgentLog $extractLog "SUCCESS wrote $IrPath"

.\tools\Invoke-GeminiTranslateIrChunks.ps1 `
    -IrPath $IrPath `
    -OutputPath $TranslatedJsonPath `
    -BatchSize $BatchSize `
    -Model $TranslateModel `
    -LogPath ".\logs\translator_live.log"

Write-AgentLog $notionLog "START Notion DryRun"
python .\tools\publish_notion_layout.py `
    --translated-json $TranslatedJsonPath `
    --blocks-output $BlocksOutputPath `
    --result-output $PublishResultPath `
    --dry-run 2>&1 |
    Tee-Object -FilePath $notionLog -Append
if ($LASTEXITCODE -ne 0) {
    Write-AgentLog $notionLog "ERROR Notion DryRun failed"
    exit $LASTEXITCODE
}
Write-AgentLog $notionLog "SUCCESS Notion DryRun"

if (-not $DryRunOnly) {
    Write-AgentLog $notionLog "START Notion publish"
    python .\tools\publish_notion_layout.py `
        --translated-json $TranslatedJsonPath `
        --blocks-output $BlocksOutputPath `
        --result-output $PublishResultPath 2>&1 |
        Tee-Object -FilePath $notionLog -Append
    if ($LASTEXITCODE -ne 0) {
        Write-AgentLog $notionLog "ERROR Notion publish failed"
        exit $LASTEXITCODE
    }
    Write-AgentLog $notionLog "SUCCESS Notion publish"
}
