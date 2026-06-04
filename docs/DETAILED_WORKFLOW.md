# 상세 파이프라인 설명

이 문서는 Paper Notion Agent가 내부적으로 어떻게 동작하는지 설명합니다. 처음 사용하는 사람은 먼저 [README](../README.md)를 읽고, 이 문서는 구조를 깊게 이해할 때 보면 됩니다.

## 1. 전체 역할 분담

```text
Claude 또는 Codex
  - 사령관
  - 명령 실행
  - 로그 확인
  - validator 결과 해석
  - 사용자에게 진행 상황 보고

Docling/PyMuPDF 추출기
  - PDF에서 텍스트, 제목, 문단, 그림, 표, 수식 이미지를 추출
  - 공통 IR JSON 생성

validator
  - 추출 품질과 게시 품질 검사
  - FAIL이 있으면 게시 차단

Antigravity/Gemini CLI
  - 영어 텍스트만 한국어로 번역
  - 수식, 그림, 표, 인용, id, 파일 경로는 보존

Notion 게시기
  - 번역된 IR을 Notion 블록으로 변환
  - 이미지/수식 파일을 Notion file upload로 업로드
  - 최종 페이지 생성 또는 기존 페이지 교체
```

## 2. 왜 LLM에게 PDF 전체를 읽기만 시키지 않는가

논문 PDF를 Gemini 같은 LLM에게 한 번에 읽게 하면 다음 문제가 생길 수 있습니다.

- 본문을 빠뜨리고 요약해 버림
- 그림과 본문의 위치 관계가 흐려짐
- 수식 일부를 추측해서 새로 만듦
- 참고문헌과 인용을 재작성함
- 긴 논문에서 토큰 사용량이 급증함

그래서 이 프로젝트는 PDF 구조 추출을 코드로 먼저 수행합니다. LLM은 추출된 텍스트 조각을 번역하는 데만 사용합니다. 현재 권장 번역 CLI는 Antigravity CLI이며, 기존 스크립트 호환을 위해 환경 변수 이름은 `GEMINI_COMMAND`를 그대로 사용합니다.

## 3. IR JSON 계약

IR은 중간 표현입니다. Notion에 바로 올리는 파일이 아니라, 추출기와 번역기와 게시기 사이의 계약입니다.

대표 구조:

```json
{
  "schema_version": "paper-ir-v2",
  "extraction_method": "docling",
  "source_pdf": "D:/download/paper.pdf",
  "title_original": "Paper Title",
  "sections": [
    {
      "id": "docling_page_0001",
      "heading_original": "Page 1",
      "blocks": [
        {
          "id": "block.p0001_001",
          "type": "paragraph",
          "text_original": "English paragraph..."
        },
        {
          "id": "eq.p0001_001",
          "type": "equation_image",
          "image_path": "docling_assets/equations/page_0001_equation_0001.png"
        }
      ]
    }
  ],
  "media": []
}
```

번역 후에는 같은 구조에 한국어 필드가 추가됩니다.

```json
{
  "text_original": "English paragraph...",
  "text_ko": "한국어 번역 문단..."
}
```

중요한 점:

- `id`는 바뀌면 안 됩니다.
- `image_path`는 바뀌면 안 됩니다.
- 수식 이미지와 그림 이미지는 번역 대상이 아닙니다.
- 인용 `[1]`, `[21,22]`는 보존해야 합니다.

## 4. 추출 backend

### Docling backend

현재 기본 backend입니다.

파일:

```text
extractor_backends/docling_backend.py
```

역할:

- Docling으로 PDF 구조를 읽습니다.
- 제목, 본문, 그림, 표, 수식을 순서대로 IR에 넣습니다.
- 그림과 수식은 `docling_assets/` 아래 PNG로 저장합니다.
- 이상한 제어문자와 깨진 글리프를 최대한 정리합니다.

장점:

- 일반 논문에서 문단 구조가 안정적입니다.
- PyMuPDF보다 문단 파편화가 적습니다.
- Dynamic Window 테스트 논문에서 validator를 통과했습니다.

### PyMuPDF backend

구버전 fallback입니다.

파일:

```text
tools/extract_pdf_layout_ir.py
```

역할:

- PDF 좌표를 직접 보고 텍스트, 수식, 그림을 crop합니다.
- 특정 논문에서는 수식 이미지 보존이 좋습니다.
- 하지만 논문에 따라 문단이 너무 잘게 쪼개질 수 있습니다.

## 5. 추출 gate

추출이 끝나면 바로 번역하지 않습니다. 먼저 영어 IR을 Notion 블록 형태로 dry-run한 뒤 validator가 검사합니다.

검사 항목 예:

- 원본 PDF 대비 텍스트 커버리지
- 빈 인용
- 깨진 문자
- private-use 글리프
- 이미지 파일 누락
- 너무 짧은 문단이 과도하게 많은지
- Notion inline equation이 안전한지

여기서 실패하면 번역을 시작하지 않습니다. Antigravity/Gemini quota를 아끼기 위한 설계입니다.

## 6. Antigravity/Gemini 번역 단계

파일:

```text
tools/Invoke-GeminiTranslateIrChunks.ps1
```

동작:

1. IR에서 번역 가능한 항목만 수집합니다.
2. batch 단위로 `.env`의 `GEMINI_COMMAND`에 지정된 CLI에 보냅니다.
3. Antigravity/Gemini는 JSON만 반환해야 합니다.
4. batch 결과를 `translation_0001.json`처럼 저장합니다.
5. 모든 batch가 끝나면 `translated.json`을 생성합니다.

번역 대상:

- 제목
- 섹션 제목
- 문단
- 그림 캡션
- 표 캡션

번역하지 않는 것:

- block id
- image path
- 수식 이미지
- 인용 번호
- 파일 경로
- 알고리즘명, 모델명, 데이터셋명 같은 고유명사

## 7. batch 캐시 구조

번역기는 batch 결과를 저장합니다.

예:

```text
output_adhoc/paper/translation_chunks_b5/
  prompt_0001.txt
  translation_0001.json
  prompt_0002.txt
  translation_0002.json
```

중간에 Antigravity/Gemini 오류가 나면 같은 명령을 다시 실행하면 됩니다. 이미 성공한 batch는 재사용됩니다.

BatchSize가 바뀌면 chunk 구성이 달라지므로 다른 캐시 폴더를 사용합니다.

```text
translation_chunks_b1
translation_chunks_b5
```

## 8. Notion dry-run

파일:

```text
tools/publish_notion_layout.py
```

먼저 실제 Notion에 쓰지 않고 블록 JSON만 만듭니다.

```text
blocks.json
result_dry.json
```

이 단계에서 Notion 블록 수, 업로드할 이미지 수, 수식 처리 상태를 확인할 수 있습니다.

## 9. 게시 gate

번역된 Notion 블록을 다시 validator가 검사합니다.

이 단계에서 실패하면 Notion에 게시하지 않습니다.

대표 실패 원인:

- Antigravity/Gemini가 원문에 없던 수식을 만들어 붙임
- 깨진 문자 또는 private glyph가 남음
- 이미지 경로가 깨짐
- Notion equation으로 만들 수 없는 수식 조각이 남음

## 10. Notion live publish

`--publish` 옵션이 있을 때만 실제 게시합니다.

새 페이지:

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf" --publish
```

기존 페이지 교체:

```powershell
.\.venv\Scripts\python.exe run_paper.py "D:\download\paper.pdf" --publish --page-id <페이지_ID> --replace
```

게시기는 다음 일을 합니다.

- Notion 페이지 생성 또는 기존 페이지 내용 삭제
- paragraph, heading, image, equation 블록 생성
- 그림/표/수식 PNG를 Notion file upload로 업로드
- 90개 단위로 block append

## 11. 수식 처리 방식

표시 수식과 행렬은 기본적으로 이미지로 보존합니다. PDF의 수식을 LaTeX로 완벽하게 복원하려 하면 깨질 확률이 높기 때문입니다.

문장 안의 짧고 안전한 inline 수식은 `$...$` 형태로 감지되면 Notion inline equation으로 변환합니다.

게시기는 안전하지 않은 inline equation을 발견하면 수식으로 만들지 않고 평문으로 되돌립니다. 깨진 수식 블록을 Notion에 올리는 것보다 평문으로 남기는 것이 낫기 때문입니다.

## 12. 산출물과 Git 관리

다음 파일은 GitHub에 올리지 않습니다.

```text
.env
output/
output_adhoc/
logs/
tests/papers/*/source.pdf
.venv/
```

이 파일들은 개인 토큰, 개인 PDF, 실행 로그, 재생성 가능한 결과물이기 때문입니다.

GitHub에는 코드, 문서, 테스트 harness, 예시 설정 파일만 올립니다.
