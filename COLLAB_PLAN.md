# 개발 협업 계획

이 파일은 개발 과정에서의 기준 문서입니다.

## 목표

영어 논문 PDF를 한국어로 번역해 Notion에 게시하되, 다양한 PDF 레이아웃에 대응할 수 있는 구조를 만든다.

## 핵심 제약

- 유료 번역 API를 추가로 사용하지 않습니다.
- 이미 로그인된 Gemini CLI를 번역에 사용합니다.
- Claude/Codex는 사령관 역할을 하며 긴 논문을 직접 번역하지 않습니다.
- validator를 통과하지 못한 페이지는 게시하지 않습니다.
- `.env`, 개인 PDF, 로그, 산출물은 GitHub에 올리지 않습니다.

## 현재 파이프라인

```text
orchestrator
  -> extractor backend
  -> validator
  -> translation
  -> Notion dry-run
  -> validator
  -> live publish
```

## backend 상태

| backend | 상태 | 설명 |
|---|---|---|
| Docling | 현재 기본 | 설치가 쉽고 문단 구조가 안정적입니다. |
| PyMuPDF | fallback | 수식 crop에는 강하지만 문단 파편화가 생길 수 있습니다. |
| GROBID | 보류 | Docker 또는 Java 기반 서버가 필요합니다. |
| Marker | 미구현 | 향후 후보입니다. |

## 개발 원칙

- publish 또는 validator FAIL 기준을 바꾸는 코드는 반드시 리뷰가 필요합니다.
- 표시 수식과 행렬은 기본적으로 이미지 crop을 사용합니다.
- inline 수식은 안전하게 검증된 경우에만 Notion equation으로 변환합니다.
- 깨질 가능성이 있는 수식은 평문으로 demote합니다.
- 테스트 corpus에서 validator 결과를 확인한 뒤 backend를 판단합니다.

## 현재 권장 실행

```powershell
.\.venv\Scripts\python.exe run_paper.py "<PDF 경로>"
```

기본 실행은 dry-run까지만 수행합니다. 실제 게시에는 `--publish`가 필요합니다.
