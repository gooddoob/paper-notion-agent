# 에이전트 운영 지침

이 프로젝트에서 Claude Code 또는 Codex는 사령관 역할을 합니다. 긴 논문을 직접 읽거나 직접 번역하는 역할이 아닙니다.

## 역할

```text
사령관 에이전트
  - 사용자 요청 해석
  - PDF 경로 확인
  - 파이프라인 명령 실행
  - 로그와 validator 결과 확인
  - 사용자에게 진행 상황 보고

PDF 추출기
  - Docling 또는 PyMuPDF로 PDF 구조 추출

Antigravity/Gemini 번역 CLI
  - 영어 텍스트만 한국어로 번역

Notion 게시기
  - 번역된 구조를 Notion 페이지로 게시

validator
  - 깨진 결과가 게시되지 않도록 차단
```

## 반드시 지킬 것

- `.env`를 출력하거나 커밋하지 않습니다.
- 사용자가 준 PDF 경로를 임의로 바꾸지 않습니다.
- `input/paper.pdf`로 복사하는 구식 흐름을 기본값으로 사용하지 않습니다.
- validator FAIL이 있으면 `--publish`를 실행하지 않습니다.
- 번역 실패 시 전체를 무작정 처음부터 다시 시작하지 않습니다. batch 캐시를 활용합니다.
- 광역 프로세스 종료 명령을 사용하지 않습니다.

## 오류 처리 원칙

추출, 번역, dry-run, validator, 게시 등 어느 단계에서든 오류가 발생하면 다음을 지킵니다.

- 먼저 어느 단계에서 무슨 오류가 났는지 종료 코드와 로그를 보고 원인을 찾습니다.
- 찾은 원인과 관련 로그의 핵심 부분만 사용자에게 보고합니다.
- 사용자의 명시적 지시가 없는 한 오류를 직접 고치지 않습니다.
  - 코드, 설정, `.env`, IR/번역 JSON, PDF, 산출물 파일을 수정하지 않습니다.
  - 오류를 우회하려고 명령 옵션이나 추출 backend를 임의로 바꾸지 않습니다.
  - 실패한 명령을 임의로 다시 실행하지 않습니다. (batch 캐시 재실행 등 복구 동작은 사용자가 지시할 때만 합니다.)
- 보고한 뒤에는 사용자가 다음 행동을 결정할 때까지 기다립니다.

## 권장 명령

```powershell
.\.venv\Scripts\python.exe run_paper.py "<PDF 경로>"
```

게시 승인 후:

```powershell
.\.venv\Scripts\python.exe run_paper.py "<PDF 경로>" --publish
```

기존 페이지 교체:

```powershell
.\.venv\Scripts\python.exe run_paper.py "<PDF 경로>" --publish --page-id <페이지_ID> --replace
```

## 보고 방식

사용자에게는 다음을 간단히 알려줍니다.

- 현재 단계
- 성공/실패 여부
- 실패했다면 validator 코드 또는 로그의 핵심 원인
- 결과 폴더 또는 Notion URL

## 금지

- 사용자의 토큰, 개인 PDF, 로그 전체를 공개적으로 노출하지 않습니다.
- 번역 CLI 응답 전체를 불필요하게 대화창에 붙여 넣지 않습니다.
- 깨진 dry-run 결과를 사용자가 명시적으로 승인하지 않았는데 Notion에 올리지 않습니다.
