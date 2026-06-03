# RUN_PROMPT — 논문 PDF → 한국어 → Notion (v2: Docling + validator 게이트)

사용자가 PDF 경로를 주면 Claude가 사령관으로 아래 흐름을 지휘한다.

## PDF 경로 규칙
- 사용자가 준 경로를 그대로 쓴다. `input\paper.pdf`로 **복사하지 않는다**.
- 경로를 안 줬으면 임의로 시작하지 말고 물어본다.
- 공백·한글 경로는 큰따옴표로 안전하게 감싼다.

## 핵심 원칙
- Claude는 본문을 직접 읽거나 번역하지 않는다. **명령 실행 · 게이트 결과 검수 · 사용자 확인**만 한다.
- 모든 Python은 **프로젝트 venv**로 실행: `.venv\Scripts\python.exe` (전역 `python` 아님).
- 파이프라인은 `run_paper.py` 하나가 담당: 추출(Docling) → 추출 게이트 → 번역(Gemini) → dry-run → **게시 게이트**.
- **validator가 0 FAIL이어야만 라이브 게시한다.** 도구에 박혀 있어 `--publish` 없이는 Notion에 절대 안 쓴다.
- 표시 수식·행렬·그림은 원본 crop 이미지로 보존. 문장 속 인라인 수식은 깨끗하면 텍스트.

## 진행 순서

1. 경로를 `$pdf`로 잡는다. 예: `$pdf = "D:\download\paper.pdf"`

2. **dry-run까지 한 번에** (추출→게이트→번역→dry-run→게이트, 라이브 게시는 안 함):
```powershell
.venv\Scripts\python.exe run_paper.py "$pdf"
```
   결과 신호:
   - `>>> GATE PASSED. Dry-run only` → 통과, 게시 대기
   - `>>> STOP: extraction failed the gate` → 추출 불량(번역·게시 안 함, 쿼터 절약)
   - `>>> STOP: dry-run failed the gate` → 게시 안 함

3. Claude는 **게이트의 FAIL/WARN 코드와 dry-run 요약을 사용자에게 보고**한다. FAIL이 있으면 라이브로 넘어가지 말고 원인부터 설명한다.

4. 게이트 통과 + **사용자 동의 시** 라이브 게시:
   - 기존 페이지 교체: `--publish --page-id <기존ID> --replace`
   - 새 페이지: `--publish` (부모 페이지 설정 필요)
```powershell
.venv\Scripts\python.exe run_paper.py "$pdf" --publish --page-id <기존ID> --replace
```
   성공 시 `>>> PUBLISHED: <url>`. Claude는 URL을 전달한다.

5. (권장) 라이브 페이지 재검사로 실제 0 FAIL 확인:
```powershell
.venv\Scripts\python.exe tests\validate_live_page.py <페이지ID>
```

## 실패 처리
- 추출/번역/게시 실패 시 **처음부터 다시 하지 않는다.** 번역은 BatchSize별 chunk 캐시로 이어진다.
- Gemini 쿼터 소진 시 기다렸다가 같은 BatchSize로 재개.
- **게이트 FAIL은 버그가 아니라 안전장치** — 깨진 결과의 라이브 유출을 막은 것이니 원인(추출 품질·수식·citation)을 먼저 본다.
- 백그라운드 작업 중단 시 `Stop-Process -Name powershell/pwsh/node` 같은 **광역 종료 금지** (무관한 작업까지 죽임). Claude의 Stop Task로 멈추거나 특정 PID만 종료한다.

## 비고
- 기본 추출 백엔드 = Docling. 옛날/깨진 폰트 PDF는 추출 게이트(낮은 coverage 등)에서 걸러진다.
- 스캔본(이미지 PDF)은 OCR이 꺼져 있어 현재 미지원 — 추출 게이트에서 잡힌다.
- (구) `tools\extract_pdf_layout_ir.py` 직접 호출 방식은 `--backend pymupdf` 폴백으로만 남아 있다.
