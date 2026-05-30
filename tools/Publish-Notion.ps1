param(
    [string]$TranslatedJsonPath = ".\output\paper_translated.json",
    [string]$ParentPageId = "",
    [string]$NotionApiKey = "",
    [string]$NotionVersion = "",
    [string]$BlocksOutputPath = ".\output\notion_blocks.json",
    [string]$PublishResultPath = ".\output\notion_publish_result.json",
    [string]$LogPath = ".\logs\notion_live.log",
    [switch]$DryRun
)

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

function Write-Log {
    param([string]$Message)
    $dir = Split-Path -Parent $LogPath
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    [System.IO.File]::AppendAllText((Join-Path (Resolve-Path -LiteralPath $dir).Path (Split-Path -Leaf $LogPath)), $line + "`n", [System.Text.UTF8Encoding]::new($false))
    Write-Host $line
}

function Save-JsonFile {
    param([string]$Path, [object]$Value)
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    $json = $Value | ConvertTo-Json -Depth 100
    [System.IO.File]::WriteAllText((Join-Path (Resolve-Path -LiteralPath $dir).Path (Split-Path -Leaf $Path)), $json, [System.Text.UTF8Encoding]::new($false))
}

function Invoke-NotionJson {
    param(
        [string]$Method,
        [string]$Uri,
        [hashtable]$Headers,
        [object]$Body
    )

    $json = $Body | ConvertTo-Json -Depth 100
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    return Invoke-RestMethod -Method $Method -Uri $Uri -Headers $Headers -ContentType "application/json; charset=utf-8" -Body $bytes
}

function Split-Text {
    param([string]$Text, [int]$MaxLen = 1800)
    if ([string]::IsNullOrWhiteSpace($Text)) {
        return @()
    }
    $chunks = New-Object System.Collections.Generic.List[string]
    $remaining = $Text.Trim()
    while ($remaining.Length -gt $MaxLen) {
        $cut = $remaining.LastIndexOf(" ", [Math]::Min($MaxLen, $remaining.Length - 1))
        if ($cut -lt 300) { $cut = $MaxLen }
        $chunks.Add($remaining.Substring(0, $cut).Trim())
        $remaining = $remaining.Substring($cut).Trim()
    }
    if ($remaining.Length -gt 0) { $chunks.Add($remaining) }
    return $chunks.ToArray()
}

function RichText {
    param([string]$Text)
    $items = New-Object System.Collections.Generic.List[object]
    $items.Add(@{ type = "text"; text = @{ content = $Text } })
    return ,$items.ToArray()
}

function ParagraphBlocks {
    param([string]$Text)
    $items = New-Object System.Collections.Generic.List[object]
    foreach ($chunk in (Split-Text -Text $Text)) {
        $items.Add(@{
            object = "block"
            type = "paragraph"
            paragraph = @{ rich_text = (RichText $chunk) }
        })
    }
    return $items.ToArray()
}

function HeadingBlock {
    param([int]$Level, [string]$Text)
    $safeText = if ([string]::IsNullOrWhiteSpace($Text)) { "Untitled" } else { $Text }
    if ($Level -le 1) {
        return @{ object = "block"; type = "heading_1"; heading_1 = @{ rich_text = (RichText $safeText) } }
    }
    if ($Level -eq 2) {
        return @{ object = "block"; type = "heading_2"; heading_2 = @{ rich_text = (RichText $safeText) } }
    }
    return @{ object = "block"; type = "heading_3"; heading_3 = @{ rich_text = (RichText $safeText) } }
}

function BulletBlock {
    param([string]$Text)
    return @{
        object = "block"
        type = "bulleted_list_item"
        bulleted_list_item = @{ rich_text = (RichText $Text) }
    }
}

function CodeBlock {
    param([string]$Text, [string]$Language = "plain text")
    return @{
        object = "block"
        type = "code"
        code = @{
            rich_text = (RichText $Text)
            language = $Language
        }
    }
}

function DividerBlock {
    return @{ object = "block"; type = "divider"; divider = @{} }
}

function Add-Blocks {
    param(
        [System.Collections.Generic.List[object]]$List,
        [object[]]$Blocks
    )
    foreach ($b in $Blocks) {
        if ($null -ne $b) { $List.Add($b) }
    }
}

if (-not (Test-Path -LiteralPath $TranslatedJsonPath)) {
    throw "Translated JSON not found: $TranslatedJsonPath"
}

Import-DotEnv
Write-Log "START Notion formatting"

$paper = Get-Content -LiteralPath $TranslatedJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
$blocks = New-Object System.Collections.Generic.List[object]

$title = if ($paper.title_ko) { [string]$paper.title_ko } elseif ($paper.title_original) { [string]$paper.title_original } else { "Translated Paper" }

Add-Blocks $blocks @((HeadingBlock 1 $title))
if ($paper.title_original -and $paper.title_original -ne $title) {
    Add-Blocks $blocks (ParagraphBlocks ("Original title: " + $paper.title_original))
}
if ($paper.authors) {
    Add-Blocks $blocks (ParagraphBlocks ("Authors: " + (($paper.authors | ForEach-Object { [string]$_ }) -join ", ")))
}
if ($paper.source_pdf) {
    Add-Blocks $blocks (ParagraphBlocks ("Source PDF: " + $paper.source_pdf))
}
Add-Blocks $blocks @((DividerBlock))

if ($paper.summary_ko) {
    Add-Blocks $blocks @((HeadingBlock 2 "요약"))
    Add-Blocks $blocks (ParagraphBlocks ([string]$paper.summary_ko))
}

if ($paper.contributions_ko) {
    Add-Blocks $blocks @((HeadingBlock 2 "핵심 기여"))
    foreach ($item in $paper.contributions_ko) {
        Add-Blocks $blocks @((BulletBlock ([string]$item)))
    }
}

if ($paper.term_glossary) {
    Add-Blocks $blocks @((HeadingBlock 2 "핵심 용어"))
    foreach ($term in $paper.term_glossary) {
        if ($term.term -and $term.translation) {
            Add-Blocks $blocks @((BulletBlock ("{0}: {1}" -f $term.term, $term.translation)))
        } else {
            Add-Blocks $blocks @((BulletBlock ([string]$term)))
        }
    }
}

if ($paper.abstract) {
    Add-Blocks $blocks @((HeadingBlock 2 "초록"))
    foreach ($abs in $paper.abstract) {
        $text = if ($abs.text_ko) { [string]$abs.text_ko } else { [string]$abs.text }
        Add-Blocks $blocks (ParagraphBlocks $text)
    }
}

foreach ($section in $paper.sections) {
    $heading = if ($section.heading_ko) { [string]$section.heading_ko } else { [string]$section.heading_original }
    $level = if ($section.level) { [int]$section.level } else { 1 }
    Add-Blocks $blocks @((HeadingBlock ([Math]::Min($level + 1, 3)) $heading))
    if ($section.heading_original -and $section.heading_original -ne $heading) {
        Add-Blocks $blocks (ParagraphBlocks ("Original section: " + $section.heading_original))
    }
    foreach ($block in $section.blocks) {
        switch ([string]$block.type) {
            "paragraph" {
                $text = if ($block.text_ko) { [string]$block.text_ko } else { [string]$block.text }
                Add-Blocks $blocks (ParagraphBlocks $text)
            }
            "equation" {
                $label = if ($block.label) { [string]$block.label } else { [string]$block.id }
                Add-Blocks $blocks (ParagraphBlocks $label)
                Add-Blocks $blocks @((CodeBlock ([string]$block.latex) "latex"))
            }
            "figure" {
                $label = if ($block.label) { [string]$block.label } else { [string]$block.id }
                $caption = if ($block.caption_ko) { [string]$block.caption_ko } else { [string]$block.caption_original }
                Add-Blocks $blocks @((BulletBlock ("{0}: {1}" -f $label, $caption)))
            }
            "table" {
                $label = if ($block.label) { [string]$block.label } else { [string]$block.id }
                $caption = if ($block.caption_ko) { [string]$block.caption_ko } else { [string]$block.caption_original }
                Add-Blocks $blocks @((BulletBlock ("{0}: {1}" -f $label, $caption)))
            }
            default {
                if ($block.text_ko -or $block.text) {
                    $text = if ($block.text_ko) { [string]$block.text_ko } else { [string]$block.text }
                    Add-Blocks $blocks (ParagraphBlocks $text)
                }
            }
        }
    }
}

if ($paper.references) {
    Add-Blocks $blocks @((HeadingBlock 2 "참고문헌"))
    foreach ($ref in $paper.references) {
        $text = if ($ref.text) { [string]$ref.text } else { [string]$ref }
        Add-Blocks $blocks @((BulletBlock $text))
    }
}

$blockArray = $blocks.ToArray()
$dryPayload = @{ title = $title; block_count = $blockArray.Count; children = $blockArray }
Save-JsonFile -Path $BlocksOutputPath -Value $dryPayload
Write-Log "Wrote block preview: $BlocksOutputPath"
Write-Log "Block count: $($blockArray.Count)"

if ($DryRun) {
    Write-Log "DryRun enabled. Notion API was not called."
    return
}

if ([string]::IsNullOrWhiteSpace($NotionApiKey)) {
    $NotionApiKey = $env:NOTION_API_KEY
}
if ([string]::IsNullOrWhiteSpace($ParentPageId)) {
    $ParentPageId = $env:NOTION_PARENT_PAGE_ID
}
if ([string]::IsNullOrWhiteSpace($NotionVersion)) {
    $NotionVersion = if ($env:NOTION_VERSION) { $env:NOTION_VERSION } else { "2026-03-11" }
}
if ([string]::IsNullOrWhiteSpace($NotionApiKey)) {
    throw "NOTION_API_KEY is required."
}
if ([string]::IsNullOrWhiteSpace($ParentPageId)) {
    throw "NOTION_PARENT_PAGE_ID or -ParentPageId is required."
}

$headers = @{
    "Authorization" = "Bearer $NotionApiKey"
    "Notion-Version" = $NotionVersion
}

$initialChildren = @($blockArray | Select-Object -First 90)
$pageBody = @{
    parent = @{ page_id = $ParentPageId }
    properties = @{
        title = @{
            title = @(@{ type = "text"; text = @{ content = $title } })
        }
    }
    children = $initialChildren
}

Write-Log "Creating Notion page"
$page = Invoke-NotionJson -Method Post -Uri "https://api.notion.com/v1/pages" -Headers $headers -Body $pageBody
$pageId = $page.id

$remaining = @($blockArray | Select-Object -Skip 90)
for ($i = 0; $i -lt $remaining.Count; $i += 90) {
    $batch = @($remaining[$i..([Math]::Min($i + 89, $remaining.Count - 1))])
    if ($batch.Count -eq 0) { continue }
    Write-Log ("Appending blocks {0}-{1}" -f ($i + 91), ($i + 90 + $batch.Count))
    $appendBody = @{ children = $batch }
    Invoke-NotionJson -Method Patch -Uri "https://api.notion.com/v1/blocks/$pageId/children" -Headers $headers -Body $appendBody | Out-Null
}

$result = @{
    title = $title
    page_id = $pageId
    url = $page.url
    block_count = $blockArray.Count
    notion_version = $NotionVersion
}
Save-JsonFile -Path $PublishResultPath -Value $result
Write-Log "SUCCESS notion published"
Write-Log ("URL: {0}" -f $page.url)
