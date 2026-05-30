# Paper Notion Agent Instructions

This project translates English academic PDFs into Korean Notion pages while preserving figures, displayed equations, matrix layouts, citations, labels, and technical terms. Claude is the orchestrator. Deterministic Python extraction reads the PDF. Gemini only translates extracted text chunks.

## Workflow

When asked to process a paper:

1. Use the PDF path provided by the user. Do not copy it to `input/paper.pdf` unless the user explicitly asks. If no path is provided, ask for the PDF path before starting.
2. Run code-based PDF layout extraction. Do not use Gemini for PDF text extraction.

```powershell
python .\tools\extract_pdf_layout_ir.py "<USER_PDF_PATH>" --output .\output\paper_layout_ir.json --output-dir .\output\layout_assets
```

3. Check mechanically, not semantically: `output/paper_layout_ir.json` is valid JSON, section count is nonzero, block count is nonzero, and media/image count is plausible. Displayed equations and matrices should appear as `equation_image` blocks with local image paths. Running headers, footers, logo/control-character text, and page-only headings should not dominate the Notion output; logical paper headings should appear as heading blocks.
4. Run Gemini chunked translation from the extracted IR:

```powershell
.\tools\Invoke-GeminiTranslateIrChunks.ps1 -IrPath .\output\paper_layout_ir.json -OutputPath .\output\paper_layout_translated.json -BatchSize 1 -Model gemini-3-flash-preview -LogPath .\logs\translator_live.log
```

5. Confirm `output/paper_layout_translated.json` is valid JSON and contains Korean fields such as `title_ko`, section `heading_ko`, paragraph `text_ko`, and figure `caption_ko`.
6. Run Notion DryRun:

```powershell
python .\tools\publish_notion_layout.py --translated-json .\output\paper_layout_translated.json --blocks-output .\output\notion_layout_blocks.json --result-output .\output\notion_layout_publish_result.json --dry-run
```

7. If DryRun passes, publish:

```powershell
python .\tools\publish_notion_layout.py --translated-json .\output\paper_layout_translated.json --blocks-output .\output\notion_layout_blocks.json --result-output .\output\notion_layout_publish_result.json
```

## Logging

- Extraction output: `output/paper_layout_ir.json`
- Extracted assets: `output/layout_assets/`
- Translation progress logs: `logs/translator_live.log`
- Notion preview/result: `output/notion_layout_blocks.json`, `output/notion_layout_publish_result.json`

## Constraints

- Do not modify the source PDF.
- Do not spend Claude tokens translating long paper prose unless explicitly requested.
- Do not spend Claude tokens reading the paper body for semantic QA during normal runs.
- Do not translate equations, variable names, model names, dataset names, citation markers, or labels like `Figure 1`, `Table 2`, `Eq. (3)`.
- Do not replace the deterministic PDF extractor with LLM extraction.
- Convert inline math to Notion inline equation when the extractor has safely wrapped it in `$...$` using span coordinates or when the PDF text already has explicit math delimiters. Unsafe or ambiguous fragments must fall back to plain text without exposing literal `$` delimiters.
- Do not use broad process kills such as `Stop-Process -Name powershell`, `Stop-Process -Name pwsh`, or `Stop-Process -Name node` during recovery. Those commands kill the 4-pane log watchers and unrelated jobs. Stop Claude background tasks through the tool UI, or terminate only a verified specific PID.
- Do not print `NOTION_API_KEY`.
