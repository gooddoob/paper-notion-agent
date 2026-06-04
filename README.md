# Paper Notion Agent

영어 논문 PDF를 로컬에서 구조화하고, 본문만 한국어로 번역한 뒤, 수식/그림/표/인용을 보존해서 Notion 페이지로 게시하는 Windows용 에이전트 파이프라인입니다.

이 프로젝트의 핵심 원칙은 간단합니다.

- PDF 원문 추출은 LLM에게 맡기지 않고, Docling/PyMuPDF 기반 코드 추출기로 처리합니다.
- 번역은 `.env`의 `GEMINI_COMMAND`에 지정된 CLI가 담당합니다. 기본 권장은 Antigravity CLI(`agy.exe`)입니다.
- Claude Code 또는 Codex는 긴 논문을 직접 번역하지 않고, 실행 순서 관리와 결과 검수만 맡습니다.
- Notion에 실제 게시하기 전 validator가 깨진 수식, 깨진 문자, 누락 이미지, 문단 파편화 등을 검사합니다.

## 전체 흐름

```text
PDF
  -> Docling/PyMuPDF 추출기
  -> IR JSON
  -> validator 1차 검사
  -> Antigravity/Gemini 배치 번역
  -> 번역된 IR JSON
  -> Notion 블록 dry-run
  -> validator 2차 검사
  -> Notion 게시
```

## 준비물

Windows PowerShell 기준으로 사용합니다.

1. Python 3.10 이상
2. Git
3. Windows Terminal
4. Antigravity CLI
5. Claude Code CLI 또는 Codex CLI
6. Notion 계정과 Notion integration

Antigravity CLI는 먼저 로그인되어 있어야 합니다.

```powershell
agy
```

처음 실행하면 브라우저 로그인 또는 권한 안내가 나옵니다.

## 설치

```powershell
git clone https://github.com/gooddoob/paper-notion-agent.git
cd paper-notion-agent

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 환경 변수 설정

`.env.example` 파일을 복사해서 `.env`를 만듭니다.

```powershell
Copy-Item .env.example .env
notepad .env
```

필수 값:

```text
NOTION_API_KEY=ntn_xxx
NOTION_PARENT_PAGE_ID=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
GEMINI_COMMAND=C:\Users\<사용자명>\AppData\Local\agy\bin\agy.exe
ORCHESTRATOR_COMMAND=
NOTION_VERSION=2026-03-11
```

`NOTION_API_KEY`는 Notion 개발자 페이지에서 만든 internal integration token입니다.

`NOTION_PARENT_PAGE_ID`는 결과 페이지를 만들 부모 Notion 페이지 ID입니다. 부모 페이지에는 반드시 만든 integration을 연결해야 합니다.

## Notion 연결 방법

1. Notion에서 결과를 모을 빈 페이지를 만듭니다.
2. 우측 상단 `공유` 또는 `...` 메뉴를 엽니다.
3. `연결` 또는 `Connections`에서 만든 integration을 추가합니다.
4. 페이지 URL에서 32자리 page id를 복사합니다.
5. `.env`의 `NOTION_PARENT_PAGE_ID`에 넣습니다.

자세한 설명은 [상세 흐름 문서](docs/DETAILED_WORKFLOW.md)를 참고하세요.

## 환경 점검

```powershell
.\tools\Test-PaperAgent.ps1
```

`NOTION_API_KEY`, `NOTION_PARENT_PAGE_ID`, 번역 CLI, 실행 파일들이 `OK`로 나와야 합니다.

## 가장 쉬운 실행 방식

4분할 터미널을 띄웁니다.

```powershell
.\tools\Start-PaperAgent.ps1
```

창의 의미:

```text
좌상단: Claude 또는 Codex 사령관 채팅
우상단: PDF 추출 로그
좌하단: Antigravity 번역 로그
우하단: Notion 게시 로그
```

좌상단 Claude 창에 이렇게 말합니다.

```text
"D:\download\paper.pdf" 이 논문을 한국어로 번역해서 Notion에 정리해줘.
RUN_PROMPT.md 순서대로 진행해줘.
```

PDF 경로는 원하는 위치의 실제 PDF 경로로 바꾸면 됩니다. `input/paper.pdf`로 복사할 필요가 없습니다.

## 직접 실행 방식

사령관 없이 한 번에 dry-run까지 실행하려면:

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf"
```

성공하면 마지막에 다음과 비슷한 메시지가 나옵니다.

```text
>>> GATE PASSED. Dry-run only (no --publish).
```

실제 Notion에 새 페이지를 게시하려면:

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf" --publish
```

기존 Notion 페이지를 교체하려면:

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf" --publish --page-id <기존_페이지_ID> --replace
```

## 결과 파일

기본 결과는 `output_adhoc\<PDF파일명>\` 아래에 생깁니다.

```text
ir.json             추출된 논문 구조
translated.json     한국어 번역이 붙은 논문 구조
blocks_en.json      영어 dry-run Notion 블록
blocks.json         한국어 dry-run Notion 블록
translate.log       번역 로그
result_dry.json     dry-run 결과
result_live.json    실제 게시 결과
docling_assets/     그림, 표, 수식 이미지
```

이 폴더는 재생성 가능한 산출물이므로 GitHub에는 올리지 않습니다.

## 자주 나는 오류

### Antigravity/Gemini capacity 또는 quota 오류

번역 CLI 서버 용량 또는 계정 한도 문제입니다. `translate.log`를 보고 나중에 같은 명령을 다시 실행하면 이미 완료된 batch는 캐시를 재사용합니다.

### Notion 권한 오류

대부분 부모 페이지에 integration을 연결하지 않은 경우입니다. Notion 페이지에서 integration을 다시 연결하세요.

### validator가 실패해서 게시가 안 됨

정상적인 안전장치입니다. 깨진 문서가 Notion에 올라가는 것을 막는 단계입니다. 실패 코드와 경고를 확인한 뒤 추출 backend나 원본 PDF를 바꿔야 합니다.

### 결과가 너무 잘게 쪼개짐

가능하면 기본값인 Docling backend를 사용하세요. PyMuPDF fallback은 특정 논문에서는 문단을 과도하게 분할할 수 있습니다.

## 더 자세한 문서

- [상세 파이프라인 설명](docs/DETAILED_WORKFLOW.md)
- [실행 지침](RUN_PROMPT.md)
