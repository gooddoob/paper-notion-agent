# RUN_PROMPT - 논문 PDF를 한국어 Notion 페이지로 만들기

이 파일은 Claude Code 또는 Codex가 사령관 역할을 할 때 따라야 하는 실행 순서입니다.

## 기본 원칙

- 사용자가 준 PDF 경로를 그대로 사용합니다.
- PDF를 `input\paper.pdf`로 복사하지 않습니다.
- Claude/Codex는 긴 논문 본문을 직접 읽고 번역하지 않습니다.
- PDF 구조 추출은 코드 추출기가 담당합니다.
- 번역은 `.env`의 `GEMINI_COMMAND`에 설정된 번역 CLI가 담당합니다. 현재 권장값은 Antigravity CLI(`agy.exe`)입니다.
- Notion 게시 전에는 반드시 validator를 통과해야 합니다.
- validator가 FAIL을 반환하면 live publish를 하지 않습니다.
- 광역 `Stop-Process -Name node,powershell,pwsh` 같은 명령은 사용하지 않습니다.

## 권장 실행

사용자가 PDF 경로를 주면 다음 명령을 우선 사용합니다.

```powershell
$pdf = "D:\download\paper.pdf"
.\.venv\Scripts\python.exe run_paper.py "$pdf"
```

이 명령은 다음 단계를 한 번에 수행합니다.

```text
Docling 추출
  -> 영어 IR dry-run
  -> 추출 품질 validator
  -> Antigravity/Gemini 배치 번역
  -> 한국어 Notion 블록 dry-run
  -> 게시 전 validator
```

기본 실행은 dry-run까지만 진행합니다. Notion에 실제로 쓰지 않습니다.

## 성공 기준

다음 메시지가 나오면 dry-run까지 성공입니다.

```text
>>> GATE PASSED. Dry-run only (no --publish).
```

사용자에게 dry-run 통과 사실과 결과 폴더를 알려줍니다.

## 실제 게시

사용자가 게시를 승인하면 새 페이지를 만듭니다.

```powershell
.\.venv\Scripts\python.exe run_paper.py "$pdf" --publish
```

기존 페이지를 갈아엎으라고 하면:

```powershell
.\.venv\Scripts\python.exe run_paper.py "$pdf" --publish --page-id <페이지_ID> --replace
```

성공하면 `PUBLISHED` URL을 사용자에게 전달합니다.

## 실패 처리

오류가 나면 원인을 찾아 사용자에게 보고만 하고, 사용자의 지시 없이 코드·설정·산출물을 직접 고치거나 명령을 임의로 다시 실행하지 않습니다. (자세한 원칙은 AGENTS.md의 "오류 처리 원칙" 참고)

### 추출 gate 실패

```text
>>> STOP: extraction failed the gate.
```

번역을 시작하지 않습니다. 번역 CLI 사용량을 아끼기 위해 여기서 멈추는 것이 맞습니다.

### dry-run gate 실패

```text
>>> STOP: dry-run failed the gate.
```

Notion에 게시하지 않습니다. 깨진 수식, 깨진 문자, 이미지 누락, 빈 인용 등이 원인일 수 있습니다.

### 번역 중간 실패

먼저 `translate.log`에서 어떤 오류인지 원인을 찾아 사용자에게 보고합니다. 임의로 고치거나 다시 실행하지 않습니다. 사용자가 재실행을 지시하면 같은 명령을 다시 실행합니다. 번역기는 batch별 캐시를 사용하므로 이미 완료된 batch는 재사용됩니다.

## 로그 위치

```text
logs\gemini_live.log        4분할 창 PDF 추출 로그
logs\translator_live.log    4분할 창 번역 로그
logs\notion_live.log        4분할 창 게시 로그
output_adhoc\<논문명>\       run_paper.py 산출물
```

## 4분할 창에서의 역할

```text
좌상단: Claude/Codex 사령관
우상단: PDF 추출 로그
좌하단: Antigravity/Gemini 번역 로그
우하단: Notion 게시 로그
```

좌상단 창에서 사용자가 다음처럼 말하면 이 파일의 순서대로 진행합니다.

```text
"D:\download\paper.pdf" 이 논문을 한국어로 번역해서 Notion에 정리해줘.
RUN_PROMPT.md 순서대로 진행해줘.
```
