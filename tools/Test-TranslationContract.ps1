param(
    [string]$IrPath = ".\output\paper_ir.json",
    [string]$TranslatedPath = ".\output\paper_translated.json",
    [string]$ReportPath = ".\output\qa_report.json"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

function Load-Json {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "File not found: $Path"
    }
    return Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
}

function Get-AllBlocks {
    param([object]$Paper)
    $items = New-Object System.Collections.Generic.List[object]
    foreach ($section in $Paper.sections) {
        foreach ($block in $section.blocks) {
            $items.Add($block)
        }
    }
    return $items.ToArray()
}

function Add-Issue {
    param(
        [System.Collections.Generic.List[object]]$Issues,
        [string]$Severity,
        [string]$Code,
        [string]$Message,
        [string]$BlockId = ""
    )
    $Issues.Add(@{
        severity = $Severity
        code = $Code
        message = $Message
        block_id = $BlockId
    })
}

$ir = Load-Json $IrPath
$translated = Load-Json $TranslatedPath
$issues = New-Object System.Collections.Generic.List[object]

$irBlocks = Get-AllBlocks $ir
$trBlocks = Get-AllBlocks $translated

$irById = @{}
foreach ($b in $irBlocks) {
    if ($b.id) { $irById[[string]$b.id] = $b }
}

$trById = @{}
foreach ($b in $trBlocks) {
    if ($b.id) { $trById[[string]$b.id] = $b }
}

foreach ($id in $irById.Keys) {
    if (-not $trById.ContainsKey($id)) {
        Add-Issue $issues "error" "missing_block" "Translated JSON is missing a source block." $id
    }
}

foreach ($id in $trById.Keys) {
    if (-not $irById.ContainsKey($id)) {
        Add-Issue $issues "warn" "extra_block" "Translated JSON has a block id that was not in source IR." $id
    }
}

$irParagraphs = @($irBlocks | Where-Object { $_.type -eq "paragraph" })
$trParagraphs = @($trBlocks | Where-Object { $_.type -eq "paragraph" })
if ($irParagraphs.Count -ne $trParagraphs.Count) {
    Add-Issue $issues "error" "paragraph_count_changed" ("Paragraph count changed: source={0}, translated={1}" -f $irParagraphs.Count, $trParagraphs.Count)
}

foreach ($source in ($irBlocks | Where-Object { $_.type -eq "equation" })) {
    $id = [string]$source.id
    if (-not $trById.ContainsKey($id)) { continue }
    $target = $trById[$id]
    if ([string]$source.latex -ne [string]$target.latex) {
        Add-Issue $issues "error" "equation_latex_changed" "Equation LaTeX changed during translation." $id
    }
    if ([string]$source.label -ne [string]$target.label) {
        Add-Issue $issues "error" "equation_label_changed" "Equation label changed during translation." $id
    }
}

foreach ($source in ($irBlocks | Where-Object { $_.type -eq "figure" -or $_.type -eq "table" })) {
    $id = [string]$source.id
    if (-not $trById.ContainsKey($id)) { continue }
    $target = $trById[$id]
    if ([string]$source.label -ne [string]$target.label) {
        Add-Issue $issues "error" "visual_label_changed" "Figure/Table label changed during translation." $id
    }
}

foreach ($term in $ir.terms_to_preserve) {
    $termText = [string]$term
    if ([string]::IsNullOrWhiteSpace($termText)) { continue }
    $translatedJson = $translated | ConvertTo-Json -Depth 100
    if ($translatedJson -notmatch [regex]::Escape($termText)) {
        Add-Issue $issues "warn" "preserved_term_not_found" ("Preserved term was not found in translated JSON: {0}" -f $termText)
    }
}

$summary = @{
    source_blocks = $irBlocks.Count
    translated_blocks = $trBlocks.Count
    source_paragraphs = $irParagraphs.Count
    translated_paragraphs = $trParagraphs.Count
    equations = @($irBlocks | Where-Object { $_.type -eq "equation" }).Count
    figures = @($irBlocks | Where-Object { $_.type -eq "figure" }).Count
    tables = @($irBlocks | Where-Object { $_.type -eq "table" }).Count
    issue_count = $issues.Count
}

$report = @{
    ok = ($issues.Count -eq 0)
    summary = $summary
    issues = $issues.ToArray()
}

$dir = Split-Path -Parent $ReportPath
if ($dir -and -not (Test-Path -LiteralPath $dir)) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path -LiteralPath $dir).Path (Split-Path -Leaf $ReportPath)), ($report | ConvertTo-Json -Depth 100), [System.Text.UTF8Encoding]::new($false))

if ($issues.Count -eq 0) {
    Write-Host "SUCCESS qa passed"
} else {
    Write-Host "WARN qa found issues: $($issues.Count)"
    foreach ($issue in $issues) {
        Write-Host ("{0} {1} {2} {3}" -f $issue.severity, $issue.code, $issue.block_id, $issue.message)
    }
}
Write-Host "Report: $ReportPath"
