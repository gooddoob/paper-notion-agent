# Paper Notion Agent

영어 논문 PDF를 코드 기반으로 추출하고, Gemini CLI로 영어 텍스트만 한국어 번역한 뒤, 이미지와 Notion 수식을 포함한 Notion 페이지로 게시하는 프로젝트입니다.

## 구조

```text
paper-notion-agent/
  output/                 중간 JSON, 이미지 asset, Notion 블록 결과
  logs/                   번역 로그
  tools/
    extract_pdf_layout_ir.py          PDF -> paper_layout_ir.json + figure/equation crops
    Invoke-GeminiTranslateIrChunks.ps1  paper_layout_ir.json -> paper_layout_translated.json
    publish_notion_layout.py          translated JSON -> Notion page with images/equations
    Invoke-GeminiPaperToNotion.ps1    한 번에 추출 -> 번역 -> 게시
    Test-PaperAgent.ps1               환경 점검
    Watch-Log.ps1                     실시간 로그 보기
    Start-PaperAgent.ps1              4분할 터미널 실행
  .claude/agents/         Claude Code subagent 정의
```

## 한 번만 준비

1. Python에서 `PyMuPDF`와 `requests`가 설치되어 있어야 합니다.
2. Gemini CLI를 설치하고 `gemini` 명령이 PowerShell에서 실행되는지 확인합니다.
3. Notion에서 integration을 만들고 대상 부모 페이지에 integration을 연결합니다.
4. `.env.example`을 참고해 환경 변수를 설정합니다.

PowerShell 예시:

```powershell
cd C:\Users\User1\Desktop\paper-notion-agent
$env:NOTION_API_KEY = "ntn_xxx"
$env:NOTION_PARENT_PAGE_ID = "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
```

환경 점검:

```powershell
.\tools\Test-PaperAgent.ps1
```

## 기본 실행 흐름

최종 사용 방식은 4분할 터미널을 먼저 띄우고, 좌상단 Claude 창에 PDF 경로를 말로 주는 방식입니다.

```powershell
cd C:\Users\User1\Desktop\paper-notion-agent
.\tools\Start-PaperAgent.ps1
```

창 역할은 다음과 같습니다.

```text
좌상: Claude 사령관 채팅
우상: PDF Extractor 로그 - PDF 텍스트/그림/수식 추출 진행도
좌하: Gemini Translator 로그 - batch 번역 진행도
우하: Notion Publisher 로그 - DryRun/게시 진행도
```

좌상단 Claude 창에 PDF 경로를 포함해서 말하면 됩니다.

```text
"C:\Users\User1\Desktop\paper.pdf" 이 PDF를 읽어서 논문 본문만 한국어로 번역하고 Notion에 정리해줘.
RUN_PROMPT.md 순서대로 진행해줘.
```

터미널 4분할 없이 직접 실행할 때는 아래 순서입니다.

```powershell
$pdf = "C:\Users\User1\Desktop\paper.pdf"

python .\tools\extract_pdf_layout_ir.py $pdf --output .\output\paper_layout_ir.json --output-dir .\output\layout_assets

.\tools\Invoke-GeminiTranslateIrChunks.ps1 `
  -IrPath .\output\paper_layout_ir.json `
  -OutputPath .\output\paper_layout_translated.json `
  -BatchSize 1 `
  -Model gemini-3-flash-preview `
  -LogPath .\logs\translator_live.log

python .\tools\publish_notion_layout.py `
  --translated-json .\output\paper_layout_translated.json `
  --blocks-output .\output\notion_layout_blocks.json `
  --result-output .\output\notion_layout_publish_result.json `
  --dry-run

python .\tools\publish_notion_layout.py `
  --translated-json .\output\paper_layout_translated.json `
  --blocks-output .\output\notion_layout_blocks.json `
  --result-output .\output\notion_layout_publish_result.json
```

한 번에 실행하려면:

```powershell
.\tools\Invoke-GeminiPaperToNotion.ps1 -PdfPath "C:\Users\User1\Desktop\paper.pdf"
```

`-DryRunOnly`를 붙이면 Notion에 실제 게시하지 않고 `output\notion_layout_blocks.json`만 만듭니다.

## 데이터 계약

`output\paper_layout_ir.json`은 원문 구조와 이미지 경로만 담습니다. 번역하지 않습니다.

추출 단계에서 다음 정리를 수행합니다.

- 제어문자, 로고성 텍스트, 러닝헤더/푸터 제거
- `1. Introduction`, `2. ...`, `References` 같은 논문 heading 승격
- 긴 PyMuPDF 텍스트 블록 문단 재분할
- 표시 수식/행렬을 `equation_image` 블록과 PNG 파일로 보존
- 문장 속 명확한 inline 수식은 PDF span 좌표를 이용해 `$...$`로 감싸고, 게시 단계에서 Notion inline equation으로 변환

`output\paper_layout_translated.json`은 같은 구조를 유지하면서 다음 필드를 추가합니다.

- `title_ko`
- 섹션별 `heading_ko`
- 문단별 `text_ko`
- 그림 캡션의 `caption_ko`

`image_path`, block `id`, figure `label`, 인용, 변수명, 수식 표현은 보존합니다.

## 수식 처리

`publish_notion_layout.py`는 게시 단계에서 수식을 처리합니다.

- 독립된 수식 줄과 행렬은 원본 PDF 영역을 crop한 이미지로 보존합니다.
- 문장 안의 명확한 inline 수식은 추출기가 span의 font size, baseline, font flag를 보고 `$...$`로 감쌉니다.
- Gemini 번역기는 `$...$` 안의 수식을 번역하거나 재배열하지 않고 그대로 보존해야 합니다.
- 게시기는 안전 검사를 통과한 `$...$`만 Notion inline equation rich text로 변환하고, 애매하거나 깨질 가능성이 있는 조각은 평문으로 되돌립니다.

PDF에서 위첨자/아래첨자, 행렬 괄호, 분수식이 이미 일반 텍스트로 깨져 추출되는 경우가 많기 때문에, 표시 수식은 editable LaTeX보다 이미지 보존이 더 안정적입니다.
