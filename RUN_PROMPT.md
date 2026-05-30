사용자가 지정한 PDF 경로를 Claude가 사령관으로 지휘해서 처리해줘.

PDF 경로 규칙:
- 사용자가 `"C:\...\paper.pdf"` 같은 경로를 주면 그 경로를 그대로 쓴다.
- PDF를 `input\paper.pdf`로 복사하지 않는다.
- 사용자가 경로를 주지 않았으면 임의로 시작하지 말고 PDF 경로를 물어본다.
- 경로에 공백이나 한글이 있어도 PowerShell 인자로 안전하게 따옴표 처리한다.

핵심 원칙:
- Claude는 긴 논문 본문을 직접 읽거나 번역하지 않는다.
- PDF 텍스트/그림 추출은 LLM이 아니라 코드 기반 추출기 `tools\extract_pdf_layout_ir.py`가 맡는다.
- 추출기는 제어문자, 로고성 텍스트, 러닝헤더/푸터를 제거한다.
- `1. Introduction`, `2. ...`, `References` 같은 논문 구조 heading은 page heading이 아니라 실제 heading block으로 승격한다.
- 긴 PyMuPDF 텍스트 블록은 문단 단위로 재분할한다.
- Gemini는 추출된 JSON의 영어 텍스트 항목만 batch 단위로 번역한다.
- Claude는 JSON 존재 여부, 파일 크기, 유효한 JSON 여부, page/block/media 개수 같은 기계적 검수만 한다.
- Notion 게시 단계에서 표시 수식/행렬은 원본 PDF crop 이미지로 보존하고, 문장 안의 명확한 수식은 추출기가 span 좌표 기반으로 `$...$` 처리한 뒤 safe inline equation rich text로 변환한다.

진행 순서:
1. 사용자가 준 PDF 경로를 `$pdf`로 잡는다. 예: `$pdf = "C:\Users\User1\Desktop\Potokar22icra.pdf"`
2. 코드 기반 추출을 실행한다.

```powershell
python .\tools\extract_pdf_layout_ir.py $pdf --output .\output\paper_layout_ir.json --output-dir .\output\layout_assets
```

3. `output\paper_layout_ir.json`이 유효한 JSON이고 sections/blocks/media 개수가 0이 아닌지 확인한다.
4. Gemini batch 번역을 실행한다.

```powershell
.\tools\Invoke-GeminiTranslateIrChunks.ps1 -IrPath .\output\paper_layout_ir.json -OutputPath .\output\paper_layout_translated.json -BatchSize 1 -Model gemini-3-flash-preview -LogPath .\logs\translator_live.log
```

5. `output\paper_layout_translated.json`이 유효한 JSON인지 확인한다.
6. Notion DryRun을 실행한다.

```powershell
python .\tools\publish_notion_layout.py --translated-json .\output\paper_layout_translated.json --blocks-output .\output\notion_layout_blocks.json --result-output .\output\notion_layout_publish_result.json --dry-run
```

7. DryRun에서 논문 그림 이미지, 수식 이미지, inline equation 개수, 본문에 노출된 `$...$` 잔여물이 없는지 확인한다.
8. DryRun이 성공하면 실제 게시한다.

```powershell
python .\tools\publish_notion_layout.py --translated-json .\output\paper_layout_translated.json --blocks-output .\output\notion_layout_blocks.json --result-output .\output\notion_layout_publish_result.json
```

실패 처리:
- 추출이 실패하면 Gemini로 우회하지 말고 코드 기반 추출기 오류를 수정한다.
- 번역 batch가 실패하면 전체 추출부터 다시 하지 말고 번역 chunk 캐시를 기준으로 실패 batch부터 재시도한다.
- 게시가 실패하면 같은 페이지를 반복 생성하지 말고 DryRun JSON과 Notion 오류를 먼저 확인한다.
- Claude는 실패 로그와 파일 상태만 보고 다음 실행을 조율한다.
- 실패한 백그라운드 작업을 멈출 때 `Stop-Process -Name powershell`, `Stop-Process -Name pwsh`, `Stop-Process -Name node`처럼 광범위한 프로세스 종료 명령을 쓰지 않는다. 이 명령은 4분할 로그 감시 pane과 무관한 작업까지 죽인다.
- Claude Code 안의 백그라운드 작업은 Claude의 Stop Task 기능으로 중단하거나, 반드시 특정 PID를 확인한 뒤 그 PID만 종료한다.
