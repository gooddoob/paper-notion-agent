param(
    [string]$IrPath = ".\output\paper_ir.json",
    [string]$OutputPath = ".\output\paper_translated.json",
    [int]$BatchSize = 1,
    [string]$ChunksDir = "",
    [string]$GeminiCommand = "",
    [string]$Model = "",
    [string]$LogPath = ".\logs\translator_live.log",
    [string]$MirrorLogPath = "",
    [int]$MaxRetries = 6,
    [int]$RetryDelaySeconds = 60,
    [int]$GeminiTimeoutSeconds = 180,
    [string]$TargetLanguage = "Korean",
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
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    foreach ($targetPath in @($LogPath, $MirrorLogPath)) {
        if ([string]::IsNullOrWhiteSpace($targetPath)) { continue }
        $fullPath = if ([System.IO.Path]::IsPathRooted($targetPath)) {
            $targetPath
        } else {
            Join-Path (Get-Location).Path $targetPath
        }
        $dir = Split-Path -Parent $fullPath
        if ($dir -and -not (Test-Path -LiteralPath $dir)) {
            New-Item -ItemType Directory -Force -Path $dir | Out-Null
        }
        [System.IO.File]::AppendAllText($fullPath, $line + "`n", [System.Text.UTF8Encoding]::new($false))
    }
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

function Join-ProcessArguments {
    param([object[]]$Arguments)

    $quoted = @()
    foreach ($arg in $Arguments) {
        $s = [string]$arg
        if ([string]::IsNullOrEmpty($s)) {
            $quoted += '""'
        } elseif ($s -notmatch '[\s"]') {
            $quoted += $s
        } else {
            $escaped = $s -replace '\\(?=($|"))', '\\' -replace '"', '\"'
            $quoted += '"' + $escaped + '"'
        }
    }
    return ($quoted -join " ")
}

function Test-AntigravityCommand {
    param([string]$CommandText, [string]$ResolvedPath)

    $names = @()
    if (-not [string]::IsNullOrWhiteSpace($CommandText)) {
        $names += [System.IO.Path]::GetFileNameWithoutExtension($CommandText)
        $names += [System.IO.Path]::GetFileName($CommandText)
    }
    if (-not [string]::IsNullOrWhiteSpace($ResolvedPath)) {
        $names += [System.IO.Path]::GetFileNameWithoutExtension($ResolvedPath)
        $names += [System.IO.Path]::GetFileName($ResolvedPath)
    }
    return @($names | Where-Object { $_ -match '^(agy|antigravity)(\.exe)?$' }).Count -gt 0
}

function Get-AntigravityTranscriptResponse {
    param([datetime]$StartedAtUtc, [string]$Marker)

    if ([string]::IsNullOrWhiteSpace($env:USERPROFILE)) { return "" }
    $brainRoot = Join-Path $env:USERPROFILE ".gemini\antigravity-cli\brain"
    if (-not (Test-Path -LiteralPath $brainRoot)) { return "" }

    $threshold = $StartedAtUtc.ToUniversalTime().AddSeconds(-5)
    $files = @(Get-ChildItem -LiteralPath $brainRoot -Recurse -Filter transcript.jsonl -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTimeUtc -ge $threshold } |
        Sort-Object LastWriteTimeUtc -Descending)

    foreach ($file in $files) {
        $hasMarker = $false
        $lastModelContent = ""
        foreach ($line in (Get-Content -LiteralPath $file.FullName -Encoding UTF8 -ErrorAction SilentlyContinue)) {
            if ([string]::IsNullOrWhiteSpace($line)) { continue }
            try {
                $entry = $line | ConvertFrom-Json -ErrorAction Stop
            } catch {
                continue
            }

            $content = [string]$entry.content
            if ($entry.source -eq "USER_EXPLICIT" -and $content.Contains($Marker)) {
                $hasMarker = $true
            }
            if ($entry.source -eq "MODEL" -and -not [string]::IsNullOrWhiteSpace($content)) {
                $lastModelContent = $content
            }
        }

        if ($hasMarker -and -not [string]::IsNullOrWhiteSpace($lastModelContent)) {
            return $lastModelContent.Trim()
        }
    }

    return ""
}

function Add-Prop {
    param([object]$Object, [string]$Name, [object]$Value)
    if ($null -eq $Object.PSObject.Properties[$Name]) {
        $Object | Add-Member -NotePropertyName $Name -NotePropertyValue $Value
    } else {
        $Object.$Name = $Value
    }
}

function New-TranslationPrompt {
    param([object[]]$Batch)

    $batchJson = $Batch | ConvertTo-Json -Depth 20
    $lang = if ([string]::IsNullOrWhiteSpace($script:TargetLanguage)) { "Korean" } else { $script:TargetLanguage }
    $contextBlock = ""
    if (-not [string]::IsNullOrWhiteSpace($script:DocumentContext)) {
        $contextBlock = @"
Document context (reference only - this describes the whole document so you can choose the right domain sense and register. Do NOT translate, quote, or include this block in your output):
$($script:DocumentContext)

"@
    }
    return @"
You are a $lang academic translation engine.

Translate the following JSON items from English to $lang.
You are not a project assistant. Do not inspect files, logs, directories, or prior chunks.
Use only the JSON under "Input items".
Return only one valid JSON object with this exact shape:
{
  "translations": [
    {"id": "same id from input", "ko": "$lang translation"}
  ]
}

Rules:
- Keep every id exactly unchanged.
- Return exactly one translation for every input item. The output id set must exactly match the input id set.
- Translate only natural-language prose.
- Translate only the supplied source text. Do not add, infer, complete, summarize, or supplement content.
- Do not create new equations, symbols, variables, numbers, citations, or sentences that are not present in the source item.
- If the source item ends with a colon (:), the $lang translation must also end with a colon and must not append the expected equation or explanation after it.
- If an equation was removed from the source item, do not reconstruct it from context.
- Preserve citations like [1] and (Smith et al., 2024).
- Preserve labels such as Figure 1, Table 2, Eq. (3).
- Preserve LaTeX, variables, model names, dataset names, algorithm names, and all-caps method names.
- Text inside `$...`$ is an inline equation. Do not translate, edit, move, or reorder it; preserve the surrounding `$ delimiters exactly.
- Use clear $lang academic prose.
- If there is one input item, return exactly one translation.
- The response must start with { and end with }. No Markdown, no explanations.

$contextBlock
Input items:
$batchJson
"@
}

function Invoke-CheckedTranslationBatch {
    param(
        [object[]]$Batch,
        [string]$PromptPath,
        [string]$ErrorPath
    )

    $prompt = New-TranslationPrompt -Batch $Batch
    $candidateChunk = Invoke-GeminiJsonPrompt -PromptText $prompt -PromptPath $PromptPath -ErrorPath $ErrorPath
    if (-not (Test-ChunkMatchesBatch -Chunk $candidateChunk -Batch $Batch)) {
        $expectedIds = @($Batch | ForEach-Object { [string]$_.id }) -join ", "
        $actualIds = @($candidateChunk.translations | ForEach-Object { [string]$_.id }) -join ", "
        throw "Translation response id mismatch. Expected: [$expectedIds]. Got: [$actualIds]."
    }
    return $candidateChunk
}

function Invoke-SubBatchFallback {
    param(
        [object[]]$Batch,
        [int]$BatchIndex,
        [string]$PromptPath,
        [string]$ErrorPath
    )

    $promptDir = Split-Path -Parent $PromptPath
    $errorDir = Split-Path -Parent $ErrorPath
    $merged = New-Object System.Collections.Generic.List[object]
    $subBatchSize = if ($Batch.Count -le 2) { 1 } else { 2 }
    $subIndex = 0

    for ($offset = 0; $offset -lt $Batch.Count; $offset += $subBatchSize) {
        $subIndex += 1
        $end = [Math]::Min($offset + $subBatchSize - 1, $Batch.Count - 1)
        $subBatch = @($Batch[$offset..$end])
        $subPromptPath = Join-Path $promptDir ("prompt_{0:D4}_fallback_{1:D2}.txt" -f $BatchIndex, $subIndex)
        $subErrorPath = Join-Path $errorDir ("error_{0:D4}_fallback_{1:D2}.log" -f $BatchIndex, $subIndex)

        try {
            $subChunk = Invoke-CheckedTranslationBatch -Batch $subBatch -PromptPath $subPromptPath -ErrorPath $subErrorPath
        } catch {
            if ($subBatch.Count -eq 1) { throw }
            Write-Log "WARN Batch $BatchIndex fallback sub-batch $subIndex failed; splitting to single items"
            foreach ($single in $subBatch) {
                $subIndex += 1
                $singlePromptPath = Join-Path $promptDir ("prompt_{0:D4}_fallback_{1:D2}.txt" -f $BatchIndex, $subIndex)
                $singleErrorPath = Join-Path $errorDir ("error_{0:D4}_fallback_{1:D2}.log" -f $BatchIndex, $subIndex)
                $singleChunk = Invoke-CheckedTranslationBatch -Batch @($single) -PromptPath $singlePromptPath -ErrorPath $singleErrorPath
                foreach ($entry in @($singleChunk.translations)) {
                    $merged.Add($entry)
                }
            }
            continue
        }

        foreach ($entry in @($subChunk.translations)) {
            $merged.Add($entry)
        }
    }

    return [pscustomobject]@{ translations = $merged.ToArray() }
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

    $startedAtUtc = [DateTime]::UtcNow
    $stdinText = $PromptText
    if ($script:UseAntigravity) {
        # Keep a prompt.txt copy for debugging/cache, but pass the prompt body
        # directly via -p. Telling Antigravity to "read prompt.txt" made it treat
        # the call as a file-search task and return non-JSON assistant chatter.
        $agyPromptPath = Join-Path $workDir "prompt.txt"
        [System.IO.File]::WriteAllText($agyPromptPath, $PromptText, [System.Text.UTF8Encoding]::new($false))
        # Static substring guaranteed to appear in every prompt body (any language),
        # used only to locate this call's response in the Antigravity transcript.
        $script:AgyPromptMarker = "academic translation engine"
        $geminiArgs = @($script:GeminiPrefixArgs)
        if (-not [string]::IsNullOrWhiteSpace($script:GeminiModel)) {
            $geminiArgs += @("--model", $script:GeminiModel)
        }
        $geminiArgs += @(
            "-p",
            $PromptText,
            "--print-timeout",
            "$($script:GeminiTimeoutSeconds)s"
        )
        $stdinText = ""
    } else {
        $geminiArgs = @($script:GeminiPrefixArgs) + @("--output-format=json")
        if (-not [string]::IsNullOrWhiteSpace($script:GeminiModel)) {
            $geminiArgs += @("--model", $script:GeminiModel)
        }
        $geminiArgs += @("--prompt", "Follow the instructions provided on stdin. Return only the requested JSON object.")
    }

    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo.FileName = $script:GeminiExecutable
    $process.StartInfo.Arguments = Join-ProcessArguments -Arguments $geminiArgs
    $process.StartInfo.WorkingDirectory = $workDir
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.RedirectStandardInput = $true
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    $process.StartInfo.CreateNoWindow = $true
    try {
        $process.StartInfo.StandardOutputEncoding = [System.Text.Encoding]::UTF8
        $process.StartInfo.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    } catch {
        # Windows PowerShell on older .NET versions may not expose these properties.
    }

    try {
        [void]$process.Start()
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        if (-not [string]::IsNullOrEmpty($stdinText)) {
            $process.StandardInput.Write($stdinText)
        }
        $process.StandardInput.Close()

        $timeoutMs = [Math]::Max(1, $script:GeminiTimeoutSeconds) * 1000
        if (-not $process.WaitForExit($timeoutMs)) {
            $pidForError = $process.Id
            Stop-ProcessTree -ProcessId $pidForError
            [System.IO.File]::WriteAllText(
                $ErrorPath,
                "TIMEOUT_SECONDS=$script:GeminiTimeoutSeconds`nPROMPT_FILE=$promptFull`nPROCESS_ID=$pidForError`n",
                [System.Text.UTF8Encoding]::new($false)
            )
            throw "Gemini timed out after $script:GeminiTimeoutSeconds seconds. See $ErrorPath"
        }

        $stdout = $stdoutTask.Result
        $stderr = $stderrTask.Result
        $exitCode = [int]$process.ExitCode
        $raw = (($stderr, $stdout) -join "`n").Trim()
        if ($script:UseAntigravity) {
            $agyResponse = Get-AntigravityTranscriptResponse -StartedAtUtc $startedAtUtc -Marker $script:AgyPromptMarker
            if (-not [string]::IsNullOrWhiteSpace($agyResponse)) {
                $raw = $agyResponse
            }
        }
    } finally {
        if ($process) {
            $process.Dispose()
        }
    }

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
    $GeminiCommand = if ($env:GEMINI_COMMAND) { $env:GEMINI_COMMAND } else { "agy" }
}

$cmd = Get-Command $GeminiCommand -ErrorAction SilentlyContinue
if (-not $cmd) {
    throw "Translation CLI command not found: $GeminiCommand"
}
$script:UseAntigravity = Test-AntigravityCommand -CommandText $GeminiCommand -ResolvedPath $cmd.Source
$script:GeminiExecutable = $cmd.Source
$script:GeminiPrefixArgs = @()
if ((-not $script:UseAntigravity) -and [System.IO.Path]::GetExtension($script:GeminiExecutable) -ieq ".ps1") {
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
if ([string]::IsNullOrWhiteSpace($TargetLanguage)) { $TargetLanguage = "Korean" }
$script:TargetLanguage = $TargetLanguage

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
if ($script:UseAntigravity) {
    Write-Log "Translation CLI: Antigravity"
} else {
    Write-Log "Translation CLI: Gemini"
}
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

# One-time, reference-only document-context briefing injected into every batch so
# each stateless translation call knows the document's topic/domain/register.
# No extra LLM call: title + abstract for papers; headings + first paragraphs
# as a fallback for non-paper documents that have no abstract. Capped to 1500 chars.
$briefParts = New-Object System.Collections.Generic.List[string]
if ($ir.title_original) { $briefParts.Add([string]$ir.title_original) }
$absText = @($ir.abstract | Where-Object { $_.text } | ForEach-Object { [string]$_.text }) -join " "
if ($absText) {
    $briefParts.Add($absText)
} else {
    $headings = @($items | Where-Object { $_.kind -eq "heading" } | ForEach-Object { [string]$_.text })
    if ($headings.Count -gt 0) { $briefParts.Add(($headings -join "; ")) }
    foreach ($fp in @($items | Where-Object { $_.kind -eq "paragraph" } | Select-Object -First 2)) {
        $briefParts.Add([string]$fp.text)
    }
}
$docContext = (($briefParts -join " ") -replace '\s+', ' ').Trim()
if ($docContext.Length -gt 1500) { $docContext = $docContext.Substring(0, 1500) }
$script:DocumentContext = $docContext
Write-Log "Document-context briefing: $($script:DocumentContext.Length) chars"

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
        $chunk = $null
        for ($attempt = 1; $attempt -le ($MaxRetries + 1); $attempt += 1) {
            try {
                $chunk = Invoke-CheckedTranslationBatch -Batch $batch -PromptPath $promptPath -ErrorPath $errorPath
                break
            } catch {
                $message = $_.Exception.Message
                if ($script:UseAntigravity -and $batch.Count -gt 1) {
                    try {
                        Write-Log "WARN Batch $batchIndex failed as size $($batch.Count); using smaller fallback sub-batches"
                        $chunk = Invoke-SubBatchFallback -Batch $batch -BatchIndex $batchIndex -PromptPath $promptPath -ErrorPath $errorPath
                        break
                    } catch {
                        $message = "Fallback failed: $($_.Exception.Message)"
                    }
                }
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
