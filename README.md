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
4. Antigravity CLI 또는 Gemini CLI
5. Claude Code CLI 또는 Codex CLI
6. Notion 계정과 Notion integration

## Antigravity CLI 준비

번역 CLI는 기본적으로 Antigravity CLI 사용을 권장합니다. 이 프로젝트의 환경 변수 이름은 기존 호환성 때문에 `GEMINI_COMMAND`이지만, 실제 값에는 `agy.exe` 경로를 넣어도 됩니다.

1. Antigravity를 설치합니다.
2. PowerShell에서 `agy`를 실행해 로그인 또는 최초 인증을 끝냅니다.

   ```powershell
   agy
   ```

3. `agy` 명령을 찾지 못하면 전체 경로를 확인합니다. 일반적인 Windows 경로는 다음과 같습니다.

   ```text
   C:\Users\<사용자명>\AppData\Local\agy\bin\agy.exe
   ```

4. `.env`에는 다음처럼 적습니다.

   ```text
   GEMINI_COMMAND=C:\Users\<사용자명>\AppData\Local\agy\bin\agy.exe
   ```

Gemini CLI를 그대로 쓰고 싶으면 아래처럼 설정할 수도 있습니다.

```text
GEMINI_COMMAND=gemini
```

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

## Notion integration / connection 만드는 방법

Notion API를 사용하려면 먼저 Notion 개발자 페이지에서 integration을 만들고, 그 integration을 결과를 모을 페이지에 연결해야 합니다.

### 1단계: Notion 개발자 페이지에서 connection 생성

1. 브라우저에서 `https://www.notion.so/my-integrations` 또는 Notion 개발자 페이지의 `Connections`로 이동합니다.
2. `새 연결` 또는 `New integration`을 누릅니다.
3. 방식은 `OAuth`가 아니라 **Access token / Internal integration** 방식으로 만듭니다.
   - 혼자 쓰는 로컬 자동화이므로 OAuth 앱이 필요 없습니다.
   - 토큰은 요즘 `ntn_`으로 시작할 수 있습니다. 앞에 `secret_`을 붙이지 않습니다.
4. 연결 이름을 정합니다. 예: `Paper Notion Agent`
5. 권한은 최소한 아래 기능을 켭니다.
   - 콘텐츠 읽기
   - 콘텐츠 업데이트
   - 콘텐츠 삽입
6. 저장한 뒤 `Internal Integration Token` 또는 `Access token`을 복사합니다.
7. `.env`에 넣습니다.

   ```text
   NOTION_API_KEY=ntn_xxxxxxxxxxxxxxxxx
   ```

### 2단계: 결과를 모을 Notion 부모 페이지 만들기

1. Notion에서 결과를 모을 빈 페이지를 만듭니다.
   - 예: `논문 번역 모음`
2. 이 페이지 아래에 논문별 번역 페이지가 자동 생성됩니다.
3. 페이지 URL에서 32자리 page id를 복사합니다.
   - URL 예시:

     ```text
     https://www.notion.so/논문-번역-모음-36ec3390eeba80a4a11ce55c7690eb5c
     ```

   - 여기서 마지막 32자리 문자열이 page id입니다.
   - 하이픈이 있어도 되고 없어도 됩니다.
4. `.env`에 넣습니다.

   ```text
   NOTION_PARENT_PAGE_ID=36ec3390eeba80a4a11ce55c7690eb5c
   ```

### 3단계: 부모 페이지에 connection 연결

토큰을 만들었더라도, Notion 페이지에 connection을 연결하지 않으면 API가 그 페이지를 볼 수 없습니다.

1. Notion에서 부모 페이지를 엽니다.
2. 우측 상단 `...` 또는 `공유` 메뉴를 엽니다.
3. `연결`, `Connections`, 또는 `연결 추가` 항목을 찾습니다.
4. 방금 만든 integration 이름을 선택합니다. 예: `Paper Notion Agent`
5. 권한 확인 창이 나오면 허용합니다.

이 단계는 “나 자신을 초대”하는 것이 아니라, **내가 만든 Notion API connection을 해당 페이지에 붙이는 작업**입니다.

자세한 내부 동작은 [상세 흐름 문서](docs/DETAILED_WORKFLOW.md)를 참고하세요.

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

## 다국어 번역

기본 번역 언어는 한국어입니다. 다른 언어로 번역하려면 `--target-language`를 사용합니다.

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf" --target-language Japanese
```

번역 CLI(Antigravity)가 처리할 수 있는 언어면 대상 언어를 자유롭게 지정할 수 있습니다.

## 논문이 아닌 PDF (Word / PowerPoint)

논문 외 문서도 `--doc-type`으로 처리할 수 있습니다. 기본값은 `paper`입니다.

```powershell
# Word를 PDF로 저장한 문서
.\.venv\Scripts\python.exe run_paper.py "D:\download\report.pdf" --doc-type document

# PowerPoint를 PDF로 만든 슬라이드
.\.venv\Scripts\python.exe run_paper.py "D:\download\slides.pdf" --doc-type slides
```

`paper`는 제목/초록/참고문헌 같은 논문 구조 추출과 "논문 형태" 품질 검사(문단 파편화·커버리지)를 적용합니다. `document`/`slides`는 그 논문 전용 검사를 끄고, 어떤 문서든 공통으로 필요한 안전성 검사(깨진 수식·문자·이미지 누락)만 적용합니다. 자세한 내용은 [비논문 PDF 처리](docs/NON_PAPER_HANDLING.md)를 참고하세요.

## 결과 파일

기본 결과는 `output_adhoc\<PDF파일명>\` 아래에 생깁니다.

```text
ir.json             추출된 논문 구조
translated.json     대상 언어 번역이 붙은 문서 구조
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
- [비논문 PDF 처리 (Word / PowerPoint)](docs/NON_PAPER_HANDLING.md)
- [실행 지침](RUN_PROMPT.md)
