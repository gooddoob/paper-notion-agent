param(
    [string]$IrPath = ".\output\paper_ir.json",
    [string]$OutputPath = ".\output\paper_translated.json",
    [int]$BatchSize = 1,
    [string]$ChunksDir = "",
    [string]$GeminiCommand = "",
    [string]$Model = "gemini-3-flash-preview",
    [string]$LogPath = ".\logs\translator_live.log",
    [int]$MaxRetries = 6,
    [int]$RetryDelaySeconds = 60,
    [int]$GeminiTimeoutSeconds = 180,
    [switch]$Force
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

function Get-JsonObjectCandidates {
    param([string]$Text)

    $candidates = New-Object System.Collections.Generic.List[string]
    $depth = 0
    $start = -1
    $inString = $false
    $escape = $false

    for ($i = 0; $i -lt $Text.Length; $i += 1) {
        $ch = $Text[$i]
        if ($inString) {
            if ($escape) {
                $escape = $false
            } elseif ($ch -eq '\') {
                $escape = $true
            } elseif ($ch -eq '"') {
                $inString = $false
            }
            continue
        }

        if ($ch -eq '"') {
            $inString = $true
            continue
        }

        if ($ch -eq '{') {
            if ($depth -eq 0) { $start = $i }
            $depth += 1
        } elseif ($ch -eq '}') {
            if ($depth -gt 0) {
                $depth -= 1
                if ($depth -eq 0 -and $start -ge 0) {
                    $candidates.Add($Text.Substring($start, $i - $start + 1))
                    $start = -1
                }
            }
        }
    }

    return $candidates.ToArray()
}

function Repair-JsonEscapes {
    param([string]$JsonText)
    return [regex]::Replace($JsonText, '\\(?!["\\/bfnrtu])', '\\')
}

function Stop-ProcessTree {
    param([int]$ProcessId)

    $children = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ParentProcessId -eq $ProcessId })
    foreach ($child in $children) {
        Stop-ProcessTree -ProcessId ([int]$child.ProcessId)
    }
    Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
}

function Add-Prop {
    param([object]$Object, [string]$Name, [object]$Value)
    if ($null -eq $Object.PSObject.Properties[$Name]) {
        $Object | Add-Member -NotePropertyName $Name -NotePropertyValue $Value
    } else {
        $Object.$Name = $Value
    }
}

function Invoke-GeminiJsonPrompt {
    param(
        [string]$PromptText,
        [string]$PromptPath,
        [string]$ErrorPath
    )

    $promptDir = Split-Path -Parent $PromptPath
    if ($promptDir -and -not (Test-Path -LiteralPath $promptDir)) {
        New-Item -ItemType Directory -Force -Path $promptDir | Out-Null
    }
    $promptFull = Join-Path (Resolve-Path -LiteralPath $promptDir).Path (Split-Path -Leaf $PromptPath)
    [System.IO.File]::WriteAllText($promptFull, $PromptText, [System.Text.UTF8Encoding]::new($false))

    $workDir = Join-Path $script:GeminiWorkRoot ([guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force -Path $workDir | Out-Null

    $geminiArgs = @($script:GeminiPrefixArgs) + @("--output-format=json")
    if (-not [string]::IsNullOrWhiteSpace($script:GeminiModel)) {
        $geminiArgs += @("--model", $script:GeminiModel)
    }
    $geminiArgs += @("--prompt", "Follow the instructions provided on stdin. Return only the requested JSON object.")

    $raw = ""
    $exitCode = $null

    $job = Start-Job -ScriptBlock {
        param([string]$Executable, [object[]]$Arguments, [string]$WorkingDirectory, [string]$Prompt)

        Set-Location -LiteralPath $WorkingDirectory
        $ErrorActionPreference = "Continue"
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        $OutputEncoding = [System.Text.Encoding]::UTF8
        $output = $Prompt | & $Executable @Arguments 2>&1 | Out-String
        [pscustomobject]@{
            ExitCode = $LASTEXITCODE
            Output = $output
        }
    } -ArgumentList $script:GeminiExecutable, $geminiArgs, $workDir, $PromptText

    $finished = Wait-Job -Job $job -Timeout $script:GeminiTimeoutSeconds
    if (-not $finished) {
        Stop-Job -Job $job -ErrorAction SilentlyContinue
        Remove-Job -Job $job -Force -ErrorAction SilentlyContinue
        $children = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'gemini\.js' -and $_.CommandLine -match '--output-format=json' })
        foreach ($child in $children) {
            Stop-ProcessTree -ProcessId ([int]$child.ProcessId)
        }
        [System.IO.File]::WriteAllText($ErrorPath, "TIMEOUT_SECONDS=$script:GeminiTimeoutSeconds`nPROMPT_FILE=$promptFull`n", [System.Text.UTF8Encoding]::new($false))
        throw "Gemini timed out after $script:GeminiTimeoutSeconds seconds. See $ErrorPath"
    }

    $result = Receive-Job -Job $job
    Remove-Job -Job $job -Force -ErrorAction SilentlyContinue
    $exitCode = [int]$result.ExitCode
    $raw = [string]$result.Output

    if ($exitCode -ne 0) {
        [System.IO.File]::WriteAllText($ErrorPath, "LASTEXITCODE=$exitCode`n`nOUTPUT:`n$raw", [System.Text.UTF8Encoding]::new($false))
        throw "Gemini failed with exit code $exitCode. See $ErrorPath"
    }

    $modelText = $null
    $rawCandidates = @(Get-JsonObjectCandidates -Text $raw)
    for ($i = $rawCandidates.Count - 1; $i -ge 0; $i -= 1) {
        try {
            $candidate = $rawCandidates[$i] | ConvertFrom-Json -ErrorAction Stop
            if ($candidate.response) {
                $modelText = [string]$candidate.response
                break
            }
            if ($candidate.translations) {
                return $candidate
            }
        } catch {
            continue
        }
    }

    if ([string]::IsNullOrWhiteSpace($modelText)) {
        $modelText = $raw
    }

    $modelCandidates = @(Get-JsonObjectCandidates -Text $modelText)
    for ($i = $modelCandidates.Count - 1; $i -ge 0; $i -= 1) {
        $jsonText = $modelCandidates[$i]
        try {
            $parsed = $jsonText | ConvertFrom-Json -ErrorAction Stop
            if ($parsed.translations) { return $parsed }
        } catch {
            try {
                $repaired = Repair-JsonEscapes -JsonText $jsonText
                $parsed = $repaired | ConvertFrom-Json -ErrorAction Stop
                if ($parsed.translations) { return $parsed }
            } catch {
                continue
            }
        }
    }

    [System.IO.File]::WriteAllText($ErrorPath, "PARSE_ERROR=Gemini output did not contain a valid translations JSON object.`n`nOUTPUT:`n$raw", [System.Text.UTF8Encoding]::new($false))
    throw "Gemini output did not contain a valid translations JSON object. See $ErrorPath"
}

function Test-ChunkMatchesBatch {
    param(
        [object]$Chunk,
        [object[]]$Batch
    )

    if (-not $Chunk -or -not $Chunk.translations) { return $false }

    $expected = @($Batch | ForEach-Object { [string]$_.id } | Sort-Object)
    $actual = @($Chunk.translations | ForEach-Object { [string]$_.id } | Sort-Object)

    if ($expected.Count -ne $actual.Count) { return $false }
    for ($i = 0; $i -lt $expected.Count; $i += 1) {
        if ($expected[$i] -ne $actual[$i]) { return $false }
    }
    return $true
}

if (-not (Test-Path -LiteralPath $IrPath)) {
    throw "IR JSON not found: $IrPath"
}
if ($BatchSize -lt 1) {
    throw "BatchSize must be 1 or greater."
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
$script:GeminiPrefixArgs = @()
if ([System.IO.Path]::GetExtension($script:GeminiExecutable) -ieq ".ps1") {
    $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    $geminiJs = Join-Path (Split-Path -Parent $script:GeminiExecutable) "node_modules\@google\gemini-cli\bundle\gemini.js"
    if ($nodeCmd -and (Test-Path -LiteralPath $geminiJs)) {
        $script:GeminiExecutable = $nodeCmd.Source
        $script:GeminiPrefixArgs = @($geminiJs)
    }
}

if ([string]::IsNullOrWhiteSpace($Model) -and $env:GEMINI_MODEL) {
    $Model = $env:GEMINI_MODEL
}
$script:GeminiModel = $Model
$script:GeminiTimeoutSeconds = $GeminiTimeoutSeconds

if ([string]::IsNullOrWhiteSpace($ChunksDir)) {
    $ChunksDir = ".\output\translation_chunks_b$BatchSize"
}
if (-not (Test-Path -LiteralPath $ChunksDir)) {
    New-Item -ItemType Directory -Force -Path $ChunksDir | Out-Null
}
$chunksFull = (Resolve-Path -LiteralPath $ChunksDir).Path
$workRoot = Join-Path (Resolve-Path -LiteralPath ".\output").Path "gemini_translate_work"
if (-not (Test-Path -LiteralPath $workRoot)) {
    New-Item -ItemType Directory -Force -Path $workRoot | Out-Null
}
$script:GeminiWorkRoot = (Resolve-Path -LiteralPath $workRoot).Path

Write-Log "START chunked IR translation"
Write-Log "IR $IrPath"
Write-Log "Chunks dir: $ChunksDir"
Write-Log "Gemini work dir: $script:GeminiWorkRoot"
if (-not [string]::IsNullOrWhiteSpace($script:GeminiModel)) {
    Write-Log "Gemini model: $script:GeminiModel"
} else {
    Write-Log "Gemini model: CLI default/Auto"
}

$ir = Get-Content -LiteralPath $IrPath -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
$translated = ($ir | ConvertTo-Json -Depth 100) | ConvertFrom-Json
Add-Prop $translated "schema_version" "paper-translated-v1"

$items = New-Object System.Collections.Generic.List[object]

if ($ir.title_original) {
    $items.Add([pscustomobject]@{ id = "root.title"; kind = "title"; text = [string]$ir.title_original })
}

foreach ($abs in @($ir.abstract)) {
    if ($abs.text) {
        $items.Add([pscustomobject]@{ id = "abstract.$($abs.id).text"; kind = "abstract"; text = [string]$abs.text })
    }
}

foreach ($section in @($ir.sections)) {
    if ($section.heading_original) {
        $items.Add([pscustomobject]@{ id = "section.$($section.id).heading"; kind = "heading"; text = [string]$section.heading_original })
    }
    foreach ($block in @($section.blocks)) {
        if ($block.type -eq "heading" -and $block.text) {
            $items.Add([pscustomobject]@{ id = "block.$($block.id).heading"; kind = "heading"; text = [string]$block.text })
        } elseif ($block.type -eq "paragraph" -and $block.text) {
            $items.Add([pscustomobject]@{ id = "block.$($block.id).text"; kind = "paragraph"; text = [string]$block.text })
        } elseif (($block.type -eq "figure" -or $block.type -eq "table") -and $block.caption_original) {
            $items.Add([pscustomobject]@{ id = "block.$($block.id).caption"; kind = $block.type; text = [string]$block.caption_original })
        }
    }
}

Write-Log "Translatable items: $($items.Count)"

$translations = @{}
$batchIndex = 0
for ($offset = 0; $offset -lt $items.Count; $offset += $BatchSize) {
    $batchIndex += 1
    $end = [Math]::Min($offset + $BatchSize - 1, $items.Count - 1)
    $batch = @($items[$offset..$end])
    $chunkPath = Join-Path $chunksFull ("translation_{0:D4}.json" -f $batchIndex)
    $promptPath = Join-Path $chunksFull ("prompt_{0:D4}.txt" -f $batchIndex)
    $errorPath = Join-Path $chunksFull ("error_{0:D4}.log" -f $batchIndex)

    $shouldTranslate = $true
    if ((Test-Path -LiteralPath $chunkPath) -and -not $Force) {
        $existingChunk = Get-Content -LiteralPath $chunkPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if (Test-ChunkMatchesBatch -Chunk $existingChunk -Batch $batch) {
            Write-Log "Batch $batchIndex exists, reusing $chunkPath"
            $chunk = $existingChunk
            $shouldTranslate = $false
        } else {
            Write-Log "Batch $batchIndex cache mismatch, retranslating"
        }
    }

    if ($shouldTranslate) {
        Write-Log "Translating batch $batchIndex ($($batch.Count) items)"
        $batchJson = $batch | ConvertTo-Json -Depth 20
        $prompt = @"
You are a Korean academic translation engine.

Translate the following JSON items from English to Korean.
You are not a project assistant. Do not inspect files, logs, directories, or prior chunks.
Use only the JSON under "Input items".
Return only one valid JSON object with this exact shape:
{
  "translations": [
    {"id": "same id from input", "ko": "Korean translation"}
  ]
}

Rules:
- Keep every id exactly unchanged.
- Translate only natural-language prose.
- Translate only the supplied source text. Do not add, infer, complete, summarize, or supplement content.
- Do not create new equations, symbols, variables, numbers, citations, or sentences that are not present in the source item.
- If the source item ends with a colon (:), the Korean translation must also end with a colon and must not append the expected equation or explanation after it.
- If an equation was removed from the source item, do not reconstruct it from context.
- Preserve citations like [1] and (Smith et al., 2024).
- Preserve labels such as Figure 1, Table 2, Eq. (3).
- Preserve LaTeX, variables, model names, dataset names, algorithm names, and all-caps method names.
- Text inside $...$ is an inline equation. Do not translate, edit, move, or reorder it; preserve the surrounding $ delimiters exactly.
- Use clear Korean academic prose.
- If there is one input item, return exactly one translation.
- The response must start with { and end with }. No Markdown, no explanations.

Input items:
$batchJson
"@
        $chunk = $null
        for ($attempt = 1; $attempt -le ($MaxRetries + 1); $attempt += 1) {
            try {
                $chunk = Invoke-GeminiJsonPrompt -PromptText $prompt -PromptPath $promptPath -ErrorPath $errorPath
                break
            } catch {
                $message = $_.Exception.Message
                [System.IO.File]::AppendAllText($errorPath, "`n`nATTEMPT=$attempt`nERROR:`n$($_ | Out-String)", [System.Text.UTF8Encoding]::new($false))
                if ($attempt -gt $MaxRetries) {
                    Write-Log "ERROR Batch $batchIndex failed after $attempt attempts: $message"
                    throw
                }
                $delay = [int][Math]::Min($RetryDelaySeconds * [Math]::Pow(2, $attempt - 1), 600)
                Write-Log "WARN Batch $batchIndex attempt $attempt failed: $message"
                Write-Log "Retrying batch $batchIndex in $delay seconds"
                Start-Sleep -Seconds $delay
            }
        }
        $chunkJson = $chunk | ConvertTo-Json -Depth 50
        [System.IO.File]::WriteAllText($chunkPath, $chunkJson, [System.Text.UTF8Encoding]::new($false))
    }

    foreach ($entry in @($chunk.translations)) {
        if ($entry.id -and $entry.ko) {
            $translations[[string]$entry.id] = [string]$entry.ko
        }
    }
    Write-Log "Batch $batchIndex done; translations collected: $($translations.Count)"
}

if ($translations.ContainsKey("root.title")) {
    Add-Prop $translated "title_ko" $translations["root.title"]
}

foreach ($abs in @($translated.abstract)) {
    $key = "abstract.$($abs.id).text"
    if ($translations.ContainsKey($key)) {
        Add-Prop $abs "text_ko" $translations[$key]
    }
}

foreach ($section in @($translated.sections)) {
    $headingKey = "section.$($section.id).heading"
    if ($translations.ContainsKey($headingKey)) {
        Add-Prop $section "heading_ko" $translations[$headingKey]
    }
    foreach ($block in @($section.blocks)) {
        $blockHeadingKey = "block.$($block.id).heading"
        $textKey = "block.$($block.id).text"
        $captionKey = "block.$($block.id).caption"
        if ($translations.ContainsKey($blockHeadingKey)) {
            Add-Prop $block "heading_ko" $translations[$blockHeadingKey]
        }
        if ($translations.ContainsKey($textKey)) {
            Add-Prop $block "text_ko" $translations[$textKey]
        }
        if ($translations.ContainsKey($captionKey)) {
            Add-Prop $block "caption_ko" $translations[$captionKey]
        }
    }
}

if ($translated.abstract -and -not $translated.summary_ko) {
    $abstractKo = @($translated.abstract | Where-Object { $_.text_ko } | ForEach-Object { [string]$_.text_ko }) -join "`n`n"
    if ($abstractKo) {
        Add-Prop $translated "summary_ko" $abstractKo
    }
}

if ($translated.terms_to_preserve -and -not $translated.term_glossary) {
    $glossary = @($translated.terms_to_preserve | ForEach-Object { [pscustomobject]@{ term = [string]$_; translation = [string]$_ } })
    Add-Prop $translated "term_glossary" $glossary
}

$missing = @($items | Where-Object { -not $translations.ContainsKey([string]$_.id) })
if ($missing.Count -gt 0) {
    Write-Log "WARN missing translations: $($missing.Count)"
}

$outputDir = Split-Path -Parent $OutputPath
if ($outputDir -and -not (Test-Path -LiteralPath $outputDir)) {
    New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
}
$pretty = $translated | ConvertTo-Json -Depth 100
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path -LiteralPath $outputDir).Path (Split-Path -Leaf $OutputPath)), $pretty, [System.Text.UTF8Encoding]::new($false))
Write-Log "SUCCESS wrote $OutputPath"
