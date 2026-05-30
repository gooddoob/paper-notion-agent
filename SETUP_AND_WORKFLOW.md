# Paper Notion Agent 세팅 및 작동 흐름 상세 정리

이 문서는 영어 논문 PDF를 한국어 Notion 페이지로 정리하는 전체 흐름을 말로 정리한 파일이다.

핵심 구조는 다음과 같다.

```text
사용자 PDF 경로
  -> Claude Code가 전체 진행 지휘
  -> Python 추출기가 PDF에서 텍스트/그림/수식 이미지를 구조화
  -> Gemini CLI가 영어 텍스트만 한국어로 번역
  -> Python 게시기가 Notion API로 페이지 작성
```

Claude는 논문 전체를 직접 읽거나 번역하지 않는다. Claude는 사령관 역할만 한다. 실제 PDF 추출은 코드가 하고, 번역은 Gemini가 하고, Notion 작성은 Notion API가 한다.

## 1. 한 번만 세팅할 것

### 1.1 프로젝트 위치

현재 프로젝트 위치는 다음이다.

```text
C:\Users\User1\Desktop\paper-notion-agent
```

PowerShell에서 작업할 때는 항상 먼저 이 폴더로 들어간다.

```powershell
cd C:\Users\User1\Desktop\paper-notion-agent
```

### 1.2 Python 준비

PDF 구조 추출과 Notion 게시에는 Python이 필요하다.

필요한 Python 패키지는 다음이다.

```text
PyMuPDF
requests
```

설치 예시는 다음이다.

```powershell
pip install PyMuPDF requests
```

### 1.3 Gemini CLI 준비

번역은 Gemini CLI가 담당한다.

PowerShell에서 다음 명령이 실행되어야 한다.

```powershell
gemini --version
```

로그인이 안 되어 있으면 Gemini CLI에서 Google 로그인 또는 인증을 먼저 끝내야 한다.

### 1.4 Notion Integration 준비

Notion에 글을 쓰려면 Notion API 토큰이 필요하다.

해야 할 일은 다음이다.

1. Notion 개발자 페이지에서 새 integration을 만든다.
2. API 토큰을 복사한다.
3. 논문을 모아둘 Notion 페이지를 만든다.
4. 그 Notion 페이지의 공유 또는 연결 메뉴에서 방금 만든 integration을 연결한다.
5. `.env`에 토큰과 부모 페이지 ID를 넣는다.

`.env` 예시는 다음과 같다.

```powershell
NOTION_API_KEY=ntn_xxxxxxxxxxxxxxxxxxxxxxxxx
NOTION_PARENT_PAGE_ID=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

`NOTION_API_KEY`는 `ntn_`으로 시작하는 값을 그대로 넣는다. 앞에 `secret_`을 붙이지 않는다.

### 1.5 환경 점검

세팅 후 다음 명령으로 점검한다.

```powershell
.\tools\Test-PaperAgent.ps1
```

`Gemini CLI`, `NOTION_API_KEY`, `NOTION_PARENT_PAGE_ID`가 OK로 나오면 기본 준비는 끝난 것이다.

## 2. 사용자가 실제로 쓰는 방식

기본 사용 방식은 4분할 터미널을 먼저 띄우고, 좌상단 Claude 창에 PDF 경로를 말로 주는 것이다.

실행 명령:

```powershell
cd C:\Users\User1\Desktop\paper-notion-agent
.\tools\Start-PaperAgent.ps1
```

창 역할:

```text
좌상: Claude 사령관 채팅
우상: PDF Extractor 로그 - PDF 텍스트/그림/수식 추출 진행도
좌하: Gemini Translator 로그 - batch 번역 진행도
우하: Notion Publisher 로그 - DryRun/게시 진행도
```

좌상단 Claude 창에 다음처럼 말하면 된다.

예시:

```text
"C:\Users\User1\Desktop\paper.pdf" 이 논문을 한국어로 번역해서 Notion에 정리해줘.
RUN_PROMPT.md 순서대로 진행해줘.
```

중요한 점은 PDF를 `input\paper.pdf`로 복사할 필요가 없다는 것이다. 사용자가 원하는 PDF 경로를 그대로 지정하면 된다.

## 3. 전체 작동 흐름

전체 흐름은 4단계다.

```text
1단계: PDF 추출
2단계: Gemini 번역
3단계: Notion DryRun
4단계: Notion 실제 게시
```

### 3.1 1단계: PDF 추출

실행 명령은 다음과 같다.

```powershell
$pdf = "C:\Users\User1\Desktop\paper.pdf"

python .\tools\extract_pdf_layout_ir.py $pdf `
  --output .\output\paper_layout_ir.json `
  --output-dir .\output\layout_assets
```

이 단계의 담당 파일은 다음이다.

```text
tools\extract_pdf_layout_ir.py
```

이 단계에서 하는 일:

- PDF에서 텍스트 블록을 뽑는다.
- 텍스트 span의 font size, baseline, font flag를 보존해서 문장 속 명확한 inline 수식을 감지한다.
- 그림 영역을 crop해서 PNG로 저장한다.
- 표시 수식과 행렬 영역을 crop해서 PNG로 저장한다.
- 러닝헤더, 푸터, 로고성 텍스트, 제어문자를 제거한다.
- `1. Introduction`, `2. ...`, `References` 같은 논문 heading을 찾아 heading block으로 승격한다.
- `(a)`, `(b)`, `(c)`, `(d)` 같은 단독 그림 패널 라벨을 제거한다.
- `Figure 1. Cont.` 같은 이어지는 캡션 조각은 캡션으로 쓰지 않는다.
- 결과를 `paper_layout_ir.json`이라는 구조화 JSON으로 만든다.

결과물:

```text
output\paper_layout_ir.json
output\layout_assets\
```

`paper_layout_ir.json`은 아직 번역본이 아니다. 원문 텍스트, 원문 구조, 이미지 경로만 들어 있다.

### 3.2 2단계: Gemini 번역

실행 명령은 다음과 같다.

```powershell
.\tools\Invoke-GeminiTranslateIrChunks.ps1 `
  -IrPath .\output\paper_layout_ir.json `
  -OutputPath .\output\paper_layout_translated.json `
  -BatchSize 1 `
  -Model gemini-3-flash-preview `
  -LogPath .\logs\translator_live.log
```

이 단계의 담당 파일은 다음이다.

```text
tools\Invoke-GeminiTranslateIrChunks.ps1
```

이 단계에서 하는 일:

- `paper_layout_ir.json` 안의 영어 텍스트만 골라낸다.
- 제목, heading, 문단, 그림 캡션을 번역 대상으로 삼는다.
- 이미지 경로, 수식 이미지, block id는 건드리지 않는다.
- Gemini CLI에 작은 batch 단위로 번역을 요청한다.
- 번역 결과를 원래 JSON 구조에 다시 끼워 넣는다.

Gemini에게 주는 핵심 규칙:

- 원문만 번역한다.
- 원문에 없는 수식, 기호, 숫자, 문장을 추가하지 않는다.
- 원문이 콜론으로 끝나면 번역도 콜론으로 끝낸다.
- 수식이 따로 이미지로 빠진 경우, Gemini가 그 수식을 다시 만들어 붙이면 안 된다.
- `$...$` 안의 내용은 inline 수식이므로 번역, 수정, 재배열하지 않고 `$`까지 그대로 유지한다.
- 인용 `[1]`, 저자명, DOI, URL, 변수명, 모델명은 보존한다.

결과물:

```text
output\paper_layout_translated.json
```

이 파일은 원문 구조를 유지하면서 다음 필드가 추가된 형태다.

```text
title_ko
heading_ko
text_ko
caption_ko
```

### 3.3 3단계: Notion DryRun

DryRun은 실제 Notion에 글을 쓰지 않고, Notion에 보낼 block JSON만 만드는 단계다.

실행 명령은 다음과 같다.

```powershell
python .\tools\publish_notion_layout.py `
  --translated-json .\output\paper_layout_translated.json `
  --blocks-output .\output\notion_layout_blocks.json `
  --result-output .\output\notion_layout_publish_result.json `
  --dry-run
```

이 단계의 담당 파일은 다음이다.

```text
tools\publish_notion_layout.py
```

이 단계에서 확인할 것:

- Notion block 개수가 0이 아닌지
- 이미지 업로드 대상 개수가 정상인지
- 표시 수식 이미지가 포함됐는지
- inline equation 개수가 정상인지
- 본문 텍스트에 `$...$` 잔여물이 노출되지 않았는지
- 이상한 `??`, 제어문자, `Article` 접두어, `Figure N. 계속.` 같은 잡음이 남아 있지 않은지
- Gemini가 콜론 뒤에 원문에 없는 수식을 덧붙이지 않았는지

### 3.4 4단계: Notion 실제 게시

DryRun이 괜찮으면 실제 게시를 한다.

새 페이지로 게시:

```powershell
python .\tools\publish_notion_layout.py `
  --translated-json .\output\paper_layout_translated.json `
  --blocks-output .\output\notion_layout_blocks.json `
  --result-output .\output\notion_layout_publish_result.json
```

기존 페이지를 교체해서 게시:

```powershell
python .\tools\publish_notion_layout.py `
  --translated-json .\output\paper_layout_translated.json `
  --blocks-output .\output\notion_layout_blocks.json `
  --result-output .\output\notion_layout_publish_result.json `
  --page-id xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx `
  --replace
```

`--replace`는 기존 페이지의 children block을 지우고 새 block으로 다시 채운다.

## 4. 정말 상세한 내부 흐름

### 4.1 PDF 추출기 내부 흐름

`extract_pdf_layout_ir.py`는 PyMuPDF를 사용한다.

대략적인 내부 흐름:

```text
PDF 열기
  -> 페이지별 get_text("dict") 실행
  -> 텍스트 block / 이미지 block 분리
  -> 텍스트 line 정리
  -> 수식처럼 보이는 line 탐지
  -> 수식 line을 본문에서 제거
  -> 수식 영역을 PNG로 crop
  -> 그림 block을 묶고 caption과 연결
  -> 그림 영역을 PNG로 crop
  -> heading 후보 탐지
  -> 러닝헤더/푸터/잡음 제거
  -> 페이지 안에서 y좌표 기준으로 텍스트/그림/수식 순서 복원
  -> 전체를 JSON으로 저장
```

왜 Gemini로 PDF를 직접 읽지 않는가:

- Gemini가 긴 PDF를 요약해버릴 수 있다.
- 텍스트를 빠뜨리거나 순서를 바꿀 수 있다.
- 수식과 그림 위치를 안정적으로 보존하기 어렵다.
- 그래서 PDF 구조 추출은 LLM이 아니라 코드로 한다.

### 4.2 수식 처리 방식

수식은 두 종류로 나눈다.

```text
표시 수식 / 행렬:
  PDF 원본 영역을 이미지로 crop해서 Notion image block으로 넣는다.

문장 속 inline 수식:
  PDF span의 font size, baseline, font flag를 보고 확실한 짧은 수식만 $...$로 감싼다.
  이미 $...$, \(...\), \[...\]처럼 명시 delimiter가 있는 수식도 유지한다.
  게시 단계에서 safe gate를 통과한 것만 Notion inline equation으로 변환한다.
```

`X = ...`처럼 delimiter 없이 문장 중간에 있는 수식도 span 좌표상 명확하면 `$...$`로 복원한다. 다만 오탐이 의심되거나 너무 긴 수식 조각은 Notion 수식으로 억지 변환하지 않는다. 이유는 잘못 변환되면 Notion에서 “유효하지 않은 수학 공식” 오류가 뜨기 때문이다.

즉, 현재 전략은 다음이다.

```text
표시 수식은 이미지로 정확히 보존
명확한 inline 수식은 Notion inline equation으로 변환
애매한 inline 수식은 평문으로 되돌림
본문에 literal $ delimiter가 보이면 실패로 간주
```

### 4.3 Gemini 번역기 내부 흐름

`Invoke-GeminiTranslateIrChunks.ps1`는 JSON 안에서 번역 대상만 수집한다.

번역 대상:

```text
root.title
section.heading_original
paragraph.text
figure.caption_original
table.caption_original
```

번역하지 않는 것:

```text
equation_image
image_path
block id
figure label
source_pdf
bbox
page number
```

번역은 chunk 단위로 진행된다. 실패하면 이미 성공한 chunk는 재사용할 수 있다.

Gemini가 가끔 할 수 있는 문제:

- 원문에 없는 식을 덧붙임
- 콜론 뒤에 “당연히 식이 와야 한다”고 판단해서 식을 만들어 붙임
- JSON 대신 설명문을 섞음
- 서버 용량 문제로 429 오류가 남

이에 대한 방어:

- 프롬프트에서 추가/보완/추론 금지
- 콜론으로 끝나는 원문은 콜론으로 끝내라고 명시
- `$...$` inline 수식은 `$`까지 그대로 유지하라고 명시
- JSON만 반환하도록 강제
- 실패 시 재시도
- 게시 단계에서도 콜론 뒤 가짜 수식 꼬리를 한 번 더 제거

### 4.4 Notion 게시기 내부 흐름

`publish_notion_layout.py`는 번역된 JSON을 Notion block으로 바꾼다.

대략적인 흐름:

```text
translated JSON 읽기
  -> Notion page title 결정
  -> 원제 / PDF 경로 paragraph 생성
  -> section heading 생성
  -> paragraph block 생성
  -> figure/table/equation_image 파일 업로드
  -> image block 생성
  -> 90개 단위로 Notion API children append
```

이미지는 Notion file upload API를 사용한다.

게시 단계에서 하는 추가 방어:

- Notion 본문에 제목을 heading_1으로 또 만들지 않는다.
- Notion 페이지 제목 속성만 큰 제목으로 사용한다.
- `caption_suppressed`가 켜진 `Figure N. Cont.` 이미지는 캡션을 비운다.
- 콜론으로 끝나야 할 문단 뒤에 Gemini가 식을 붙였으면 잘라낸다.

## 5. 실행 중 문제가 생겼을 때

### 5.1 추출 단계 실패

증상:

```text
paper_layout_ir.json이 안 생김
sections 또는 blocks가 0개
이미지가 전혀 없음
수식 이미지가 없음
```

대처:

- Gemini로 PDF를 읽게 하지 않는다.
- `extract_pdf_layout_ir.py`를 고친다.
- PDF가 스캔 이미지라면 OCR이 필요할 수 있다.

### 5.2 번역 단계 실패

증상:

```text
Gemini output did not contain a JSON object
Invalid JSON primitive
HTTP 429
No capacity available
```

대처:

- 전체 PDF 추출부터 다시 하지 않는다.
- 번역 chunk 캐시를 기준으로 실패한 부분만 재시도한다.
- `BatchSize`를 줄인다.
- 모델을 `gemini-3-flash-preview`처럼 가벼운 모델로 지정한다.
- 오래 기다렸다가 재시도한다.

중단할 때 주의할 점:

- `Stop-Process -Name powershell`, `Stop-Process -Name pwsh`, `Stop-Process -Name node`처럼 이름 기준으로 전체 프로세스를 죽이지 않는다.
- 이 명령은 4분할 로그 감시 창과 무관한 작업까지 종료한다.
- Claude Code 백그라운드 작업은 Stop Task 기능으로 멈추거나, 정확한 PID를 확인한 뒤 해당 PID만 종료한다.

### 5.3 Notion 게시 실패

증상:

```text
Notion API error
파일 업로드 실패
페이지 권한 없음
```

대처:

- Notion integration이 대상 페이지에 연결되어 있는지 확인한다.
- `.env`의 `NOTION_API_KEY`와 `NOTION_PARENT_PAGE_ID`를 확인한다.
- 먼저 DryRun을 다시 확인한다.
- 같은 페이지를 여러 개 만들지 말고, 필요하면 `--page-id ... --replace`를 사용한다.

## 6. 결과물 파일 의미

최종적으로 중요한 파일은 다음이다.

```text
output\paper_layout_ir.json
  PDF에서 추출한 원문 구조

output\paper_layout_translated.json
  Gemini 번역이 합쳐진 최종 구조

output\layout_assets\
  그림, 표, 표시 수식 이미지

output\notion_layout_blocks.json
  Notion에 보낼 block preview

output\notion_layout_publish_result.json
  Notion 게시 결과
```

실험이나 디버깅 중에는 `missing_*`, `partial_*`, `translation_chunks_*`, `debug_*` 파일이 생길 수 있다. 최종 결과가 확인된 뒤에는 지워도 된다.

## 7. 현재 설계의 의도

이 프로젝트는 “Claude가 논문을 다 읽어서 번역하는 방식”이 아니다.

의도는 다음이다.

```text
Claude:
  전체 실행 순서 지휘, 파일 존재/크기/JSON 유효성/블록 개수 검수

Python 추출기:
  PDF에서 텍스트, 그림, 수식 위치를 안정적으로 추출

Gemini:
  영어 자연어 텍스트만 한국어로 번역

Notion 게시기:
  번역 결과와 이미지 asset을 Notion block으로 변환해 게시
```

이렇게 나눈 이유는 비용과 안정성 때문이다.

- Claude 토큰을 긴 논문 번역에 쓰지 않는다.
- Gemini가 PDF를 요약하거나 누락하는 문제를 줄인다.
- 수식과 그림은 LLM이 다시 만들지 않고 원본 이미지로 보존한다.
- 문제가 생기면 단계별로 어디서 깨졌는지 분리해서 고칠 수 있다.

## 8. 한 줄 요약

이 에이전트는 Claude가 지휘하고, Python이 PDF 구조를 뽑고, Gemini가 텍스트만 번역하고, Notion API가 최종 페이지를 만드는 4단 파이프라인이다.
