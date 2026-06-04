# 설치와 실행 흐름

이 문서는 과거 설치 메모를 정리한 파일입니다. 처음 사용하는 경우에는 [README.md](README.md)를 먼저 읽으세요.

## 설치 요약

```powershell
git clone https://github.com/gooddoob/paper-notion-agent.git
cd paper-notion-agent

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

## 필수 설정

`.env`에는 최소한 다음 값이 필요합니다.

```text
NOTION_API_KEY=ntn_xxx
NOTION_PARENT_PAGE_ID=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
GEMINI_COMMAND=C:\Users\<사용자명>\AppData\Local\agy\bin\agy.exe
```

`NOTION_API_KEY`는 절대 GitHub에 올리면 안 됩니다.

## Antigravity CLI 확인

```powershell
agy
```

로그인이 되어 있어야 합니다. CLI가 대화형 화면으로 정상 진입하면 준비된 상태입니다.

## Notion 확인

Notion integration을 만들고, 결과를 넣을 부모 페이지에 연결해야 합니다. 연결하지 않으면 API가 페이지를 찾지 못하거나 권한 오류가 납니다.

## 권장 실행

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf"
```

이 명령은 dry-run까지만 수행합니다.

실제 게시:

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf" --publish
```

기존 페이지 교체:

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf" --publish --page-id <페이지_ID> --replace
```

## 4분할 창 실행

```powershell
.\tools\Start-PaperAgent.ps1
```

창 구성:

```text
좌상단: Claude/Codex 사령관
우상단: PDF 추출 로그
좌하단: Antigravity 번역 로그
우하단: Notion 게시 로그
```

좌상단 창에서 PDF 경로를 포함해 요청하면 됩니다.

## 직접 단계별 실행

최신 권장 방식은 `run_paper.py` 하나로 실행하는 것입니다. 아래 단계별 명령은 디버깅할 때만 사용하세요.

1. PDF 추출

```powershell
.\.venv\Scripts\python.exe -c "from extractor_backends.docling_backend import extract; import json; ir=extract('D:\download\paper.pdf','output_adhoc\paper'); open('output_adhoc\paper\ir.json','w',encoding='utf-8').write(json.dumps(ir,ensure_ascii=False,indent=2))"
```

2. Antigravity/Gemini 번역

```powershell
.\tools\Invoke-GeminiTranslateIrChunks.ps1 -IrPath .\output_adhoc\paper\ir.json -OutputPath .\output_adhoc\paper\translated.json -BatchSize 5 -Model "" -LogPath .\output_adhoc\paper\translate.log
```

3. Notion dry-run

```powershell
.\.venv\Scripts\python.exe .\tools\publish_notion_layout.py --translated-json .\output_adhoc\paper\translated.json --blocks-output .\output_adhoc\paper\blocks.json --result-output .\output_adhoc\paper\result_dry.json --dry-run
```

## 문제 해결 기본 원칙

- validator FAIL이 있으면 live publish를 하지 않습니다.
- 번역 CLI quota 또는 capacity 오류는 잠시 기다렸다가 같은 명령을 다시 실행합니다.
- Notion 권한 오류는 부모 페이지에 integration이 연결되어 있는지 먼저 확인합니다.
- PDF 추출 품질이 나쁘면 다른 PDF 원본을 사용하거나 backend를 바꿔 봅니다.
