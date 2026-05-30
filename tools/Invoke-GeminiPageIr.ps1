param(
    [string]$PdfPath = "",
    [string]$OutputPath = ".\output\paper_ir.json",
    [string]$PagePdfDir = ".\output\page_pdfs",
    [string]$PageJsonDir = ".\output\page_ir",
    [string]$ManifestPath = ".\output\page_ir_manifest.json",
    [string]$GeminiCommand = "",
    [string]$LogPath = ".\logs\gemini_live.log",
    [int]$MinPageJsonBytes = 350,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)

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
    [System.IO.File]::AppendAllText((Join-Path (Resolve-Path -LiteralPath $dir).Path (Split-Path -Leaf $LogPath)), $line + "`n", $Utf8NoBom)
    Write-Host $line
}

function Extract-JsonText {
    param([string]$Text)
    $trimmed = $Text.Trim()
    if ($trimmed.StartsWith('```')) {
        $trimmed = [regex]::Replace($trimmed, '^```[a-zA-Z0-9_-]*\s*', '')
        $trimmed = [regex]::Replace($trimmed, '\s*```$', '')
    }
    $start = $trimmed.IndexOf("{")
    $end = $trimmed.LastIndexOf("}")
    if ($start -lt 0 -or $end -lt $start) {
        throw "Gemini output did not contain a JSON object."
    }
    return $trimmed.Substring($start, $end - $start + 1)
}

function Repair-JsonEscapes {
    param([string]$JsonText)
    return [regex]::Replace($JsonText, '\\(?!["\\/bfnrtu])', '\\')
}

function ConvertFrom-GeminiJson {
    param([string]$Raw)
    $modelText = $Raw
    try {
        $wrapperText = Extract-JsonText -Text $Raw
        $wrapper = $wrapperText | ConvertFrom-Json -ErrorAction Stop
        if ($wrapper.response) {
            $modelText = [string]$wrapper.response
        } else {
            $modelText = $wrapperText
        }
    } catch {
        $modelText = $Raw
    }

    $jsonText = Extract-JsonText -Text $modelText
    try {
        return $jsonText | ConvertFrom-Json -ErrorAction Stop
    } catch {
        $repaired = Repair-JsonEscapes -JsonText $jsonText
        return $repaired | ConvertFrom-Json -ErrorAction Stop
    }
}

function Add-Prop {
    param([object]$Object, [string]$Name, [object]$Value)
    if ($null -eq $Object.PSObject.Properties[$Name]) {
        $Object | Add-Member -NotePropertyName $Name -NotePropertyValue $Value
    } else {
        $Object.$Name = $Value
    }
}

function New-PageSkeleton {
    param(
        [int]$Page,
        [int]$PageCount,
        [string]$SourcePdf,
        [string]$SourceSha256,
        [string]$PagePdf
    )
    return [pscustomobject]@{
        schema_version = "paper-page-ir-v1"
        source_pdf = $SourcePdf
        source_sha256 = $SourceSha256
        page_pdf = $PagePdf
        source_page = $Page
        page_count = $PageCount
        status = "pending"
        blocks = @()
        extraction_warnings = @("skeleton only; Gemini has not filled this page yet")
    }
}

function Test-PageObject {
    param(
        [object]$PageObject,
        [int]$ExpectedPage,
        [int]$ExpectedPageCount,
        [string]$ExpectedSha256
    )

    if (-not $PageObject) { return $false }
    if ([string]$PageObject.schema_version -ne "paper-page-ir-v1") { return $false }
    if ([int]$PageObject.source_page -ne $ExpectedPage) { return $false }
    if ([int]$PageObject.page_count -ne $ExpectedPageCount) { return $false }
    if ([string]$PageObject.source_sha256 -ne $ExpectedSha256) { return $false }
    if ($null -eq $PageObject.blocks) { return $false }
    return $true
}

function Invoke-GeminiPage {
    param(
        [string]$PagePdfPath,
        [string]$PromptPath,
        [string]$ErrorPath,
        [int]$Page,
        [int]$PageCount,
        [string]$SourcePdfRef,
        [string]$SourceSha256
    )

    $pagePdfRef = ((Resolve-Path -LiteralPath $PagePdfPath).Path) -replace "\\", "/"
    $pagePrefix = "p{0:D4}" -f $Page
    $prompt = @"
You are a paper page transcription and structure engine.

Read exactly this one-page PDF and only this one-page PDF:
@$pagePdfRef

Return only one valid JSON object. Do not wrap it in Markdown.

Required JSON shape:
{
  "schema_version": "paper-page-ir-v1",
  "source_pdf": "$SourcePdfRef",
  "source_sha256": "$SourceSha256",
  "page_pdf": "$pagePdfRef",
  "source_page": $Page,
  "page_count": $PageCount,
  "status": "filled",
  "blocks": [
    {
      "id": "${pagePrefix}_001",
      "type": "paragraph",
      "page": $Page,
      "text": "",
      "citation_refs": [],
      "equation_refs": [],
      "figure_refs": [],
      "table_refs": []
    }
  ],
  "extraction_warnings": []
}

Rules:
- Do not summarize. Do not compress multiple unrelated paragraphs into a summary.
- Extract the readable natural-language text on this page in reading order.
- Use paragraph blocks for title text, headings, body paragraphs, headers, footers, and references unless the content is clearly an equation, figure caption, or table caption.
- Preserve citations, variable names, model names, dataset names, algorithm names, Figure/Table/Eq labels, and math symbols as written.
- Equations may be stored as blocks with type "equation" and a "latex" field when you can represent them.
- Figure captions use type "figure" with "label" and "caption_original".
- Table captions use type "table" with "label" and "caption_original".
- Every block id must be unique and start with ${pagePrefix}_.
- If the page has no readable content, return an empty blocks array and add an extraction warning.
- If uncertain, add a warning instead of inventing content.
"@

    $promptDir = Split-Path -Parent $PromptPath
    if ($promptDir -and -not (Test-Path -LiteralPath $promptDir)) {
        New-Item -ItemType Directory -Force -Path $promptDir | Out-Null
    }
    [System.IO.File]::WriteAllText($PromptPath, $prompt, $Utf8NoBom)
    $promptRef = ((Resolve-Path -LiteralPath $PromptPath).Path) -replace "\\", "/"

    $oldErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $raw = & $script:GeminiExecutable "--output-format=json" "--prompt=@$promptRef" 2>&1 | Out-String
    $exitCode = $LASTEXITCODE
    $ErrorActionPreference = $oldErrorActionPreference

    if ($exitCode -ne 0) {
        [System.IO.File]::WriteAllText($ErrorPath, "LASTEXITCODE=$exitCode`n`nOUTPUT:`n$raw", $Utf8NoBom)
        throw "Gemini failed on page $Page with exit code $exitCode. See $ErrorPath"
    }

    return ConvertFrom-GeminiJson -Raw $raw
}

if ([string]::IsNullOrWhiteSpace($PdfPath)) {
    throw "PdfPath is required. Example: -PdfPath `"C:\Users\User1\Desktop\paper.pdf`""
}
if (-not (Test-Path -LiteralPath $PdfPath)) {
    throw "PDF not found: $PdfPath"
}

Import-DotEnv

if ([string]::IsNullOrWhiteSpace($GeminiCommand)) {
    $GeminiCommand = if ($env:GEMINI_COMMAND) { $env:GEMINI_COMMAND } else { "gemini" }
}

$cmd = Get-Command $GeminiCommand -ErrorAction SilentlyContinue
if (-not $cmd) {
    throw "Gemini CLI command not found: $GeminiCommand"
}
$script:GeminiExecutable = $cmd.Source

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    throw "python command not found. It is required to split the PDF into one-page files."
}

$pdfFull = (Resolve-Path -LiteralPath $PdfPath).Path
$pdfRef = $pdfFull -replace "\\", "/"
$sourceSha256 = (Get-FileHash -LiteralPath $pdfFull -Algorithm SHA256).Hash.ToLowerInvariant()

foreach ($dir in @($PagePdfDir, $PageJsonDir, (Split-Path -Parent $OutputPath), (Split-Path -Parent $ManifestPath))) {
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
}

Write-Log "START Gemini page-by-page IR extraction"
Write-Log "PDF $pdfFull"
Write-Log "SHA256 $sourceSha256"

$splitScript = Join-Path $PSScriptRoot "split_pdf_pages.py"
$splitRaw = & $python.Source $splitScript $pdfFull "--output-dir" $PagePdfDir "--manifest" $ManifestPath 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) {
    Write-Log "ERROR PDF page split failed"
    throw $splitRaw
}
Write-Log "Split result: $($splitRaw.Trim())"

$manifest = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
$pageCount = [int]$manifest.page_count
if ($pageCount -lt 1) {
    throw "PDF has no pages: $PdfPath"
}
Write-Log "Page count: $pageCount"

$pageObjects = New-Object System.Collections.Generic.List[object]
for ($page = 1; $page -le $pageCount; $page += 1) {
    $pagePdfPath = Join-Path (Resolve-Path -LiteralPath $PagePdfDir).Path ("page_{0:D4}.pdf" -f $page)
    $pageJsonPath = Join-Path (Resolve-Path -LiteralPath $PageJsonDir).Path ("page_{0:D4}.json" -f $page)
    $promptPath = Join-Path (Resolve-Path -LiteralPath $PageJsonDir).Path ("prompt_{0:D4}.txt" -f $page)
    $errorPath = Join-Path (Resolve-Path -LiteralPath $PageJsonDir).Path ("error_{0:D4}.log" -f $page)
    $pagePdfRef = ((Resolve-Path -LiteralPath $pagePdfPath).Path) -replace "\\", "/"

    $pageObject = $null
    $reuse = $false
    if ((Test-Path -LiteralPath $pageJsonPath) -and -not $Force) {
        try {
            $existing = Get-Content -LiteralPath $pageJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
            $existingBytes = (Get-Item -LiteralPath $pageJsonPath).Length
            if ((Test-PageObject -PageObject $existing -ExpectedPage $page -ExpectedPageCount $pageCount -ExpectedSha256 $sourceSha256) -and $existingBytes -ge $MinPageJsonBytes -and [string]$existing.status -eq "filled") {
                $pageObject = $existing
                $reuse = $true
                Write-Log "Page $page/$pageCount exists, reusing $pageJsonPath ($existingBytes bytes)"
            }
        } catch {
            Write-Log "Page $page cache invalid, regenerating"
        }
    }

    if (-not $reuse) {
        $skeleton = New-PageSkeleton -Page $page -PageCount $pageCount -SourcePdf $pdfRef -SourceSha256 $sourceSha256 -PagePdf $pagePdfRef
        $skeletonJson = $skeleton | ConvertTo-Json -Depth 30
        [System.IO.File]::WriteAllText($pageJsonPath, $skeletonJson, $Utf8NoBom)
        $skeletonBytes = (Get-Item -LiteralPath $pageJsonPath).Length
        Write-Log "Page $page/$pageCount skeleton wrote $skeletonBytes bytes"

        $pageObject = Invoke-GeminiPage `
            -PagePdfPath $pagePdfPath `
            -PromptPath $promptPath `
            -ErrorPath $errorPath `
            -Page $page `
            -PageCount $pageCount `
            -SourcePdfRef $pdfRef `
            -SourceSha256 $sourceSha256

        Add-Prop $pageObject "schema_version" "paper-page-ir-v1"
        Add-Prop $pageObject "source_pdf" $pdfRef
        Add-Prop $pageObject "source_sha256" $sourceSha256
        Add-Prop $pageObject "page_pdf" $pagePdfRef
        Add-Prop $pageObject "source_page" $page
        Add-Prop $pageObject "page_count" $pageCount
        Add-Prop $pageObject "status" "filled"
        if ($null -eq $pageObject.PSObject.Properties["blocks"]) {
            Add-Prop $pageObject "blocks" @()
        }

        if (-not (Test-PageObject -PageObject $pageObject -ExpectedPage $page -ExpectedPageCount $pageCount -ExpectedSha256 $sourceSha256)) {
            throw "Page $page returned JSON, but schema/page/hash validation failed."
        }

        $filledJson = $pageObject | ConvertTo-Json -Depth 100
        [System.IO.File]::WriteAllText($pageJsonPath, $filledJson, $Utf8NoBom)
        $filledBytes = (Get-Item -LiteralPath $pageJsonPath).Length
        $blockCount = @($pageObject.blocks).Count
        if ($filledBytes -lt $MinPageJsonBytes) {
            throw "Page $page JSON is too small after Gemini fill: $filledBytes bytes"
        }
        Write-Log "Page $page/$pageCount filled: $filledBytes bytes, blocks=$blockCount"
    }

    $pageObjects.Add($pageObject)
}

$sections = New-Object System.Collections.Generic.List[object]
$firstText = ""
foreach ($pageObject in $pageObjects) {
    $blocks = New-Object System.Collections.Generic.List[object]
    foreach ($block in @($pageObject.blocks)) {
        $type = [string]$block.type
        if ([string]::IsNullOrWhiteSpace($type)) { $type = "paragraph" }

        if ($type -eq "equation") {
            $blocks.Add([pscustomobject]@{
                    id = [string]$block.id
                    type = "equation"
                    page = [int]$pageObject.source_page
                    label = if ($block.label) { [string]$block.label } else { [string]$block.id }
                    latex = if ($block.latex) { [string]$block.latex } else { [string]$block.text }
                })
        } elseif ($type -eq "figure") {
            $blocks.Add([pscustomobject]@{
                    id = [string]$block.id
                    type = "figure"
                    page = [int]$pageObject.source_page
                    label = if ($block.label) { [string]$block.label } else { [string]$block.id }
                    caption_original = if ($block.caption_original) { [string]$block.caption_original } else { [string]$block.text }
                })
        } elseif ($type -eq "table") {
            $blocks.Add([pscustomobject]@{
                    id = [string]$block.id
                    type = "table"
                    page = [int]$pageObject.source_page
                    label = if ($block.label) { [string]$block.label } else { [string]$block.id }
                    caption_original = if ($block.caption_original) { [string]$block.caption_original } else { [string]$block.text }
                })
        } else {
            $text = if ($block.text) { [string]$block.text } else { "" }
            if (-not $firstText -and -not [string]::IsNullOrWhiteSpace($text)) {
                $firstText = $text
            }
            $blocks.Add([pscustomobject]@{
                    id = [string]$block.id
                    type = "paragraph"
                    page = [int]$pageObject.source_page
                    text = $text
                    citation_refs = @($block.citation_refs)
                    equation_refs = @($block.equation_refs)
                    figure_refs = @($block.figure_refs)
                    table_refs = @($block.table_refs)
                })
        }
    }

    $sections.Add([pscustomobject]@{
            id = "page_{0:D4}" -f [int]$pageObject.source_page
            level = 1
            heading_original = "Page {0}" -f [int]$pageObject.source_page
            page = [int]$pageObject.source_page
            blocks = $blocks.ToArray()
        })
}

$warnings = @($pageObjects | ForEach-Object { $_.extraction_warnings } | Where-Object { $_ })
$paper = [pscustomobject]@{
    schema_version = "paper-ir-v1"
    source_pdf = $pdfRef
    source_sha256 = $sourceSha256
    extraction_method = "gemini-page-by-page"
    title_original = $firstText
    authors = @()
    venue_or_arxiv = ""
    year = ""
    abstract = @()
    keywords = @()
    terms_to_preserve = @()
    sections = $sections.ToArray()
    references = @()
    extraction_warnings = $warnings
    source = [pscustomobject]@{
        pages = $pageCount
        page_json_dir = ((Resolve-Path -LiteralPath $PageJsonDir).Path -replace "\\", "/")
        page_pdf_dir = ((Resolve-Path -LiteralPath $PagePdfDir).Path -replace "\\", "/")
    }
}

$outputDir = Split-Path -Parent $OutputPath
if ($outputDir -and -not (Test-Path -LiteralPath $outputDir)) {
    New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
}
$pretty = $paper | ConvertTo-Json -Depth 100
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path -LiteralPath $outputDir).Path (Split-Path -Leaf $OutputPath)), $pretty, $Utf8NoBom)
$totalBlocks = @($sections | ForEach-Object { $_.blocks }).Count
Write-Log "SUCCESS wrote $OutputPath pages=$pageCount blocks=$totalBlocks"
