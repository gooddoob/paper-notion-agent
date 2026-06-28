# 비논문 PDF 처리 방침

이 문서는 논문이 아닌 PDF(Word를 PDF로 저장한 문서, PowerPoint를 PDF로 만든 슬라이드, 스캔/이미지 PDF)를 이 파이프라인이 어떻게 다룰지에 대한 **설계 결정**을 기록합니다.

> 상태: **`paper` / `document` / `slides` 구현 완료. `scan`(OCR)은 추후.**
> `--doc-type` 플래그로 프로파일을 지정하며, 기본값은 `paper`라 기존 논문 동작은 그대로입니다.
>
> 사용 예:
> ```powershell
> # 논문 (기본)
> .\.venv\Scripts\python.exe run_paper.py "C:\path\paper.pdf"
> # Word를 PDF로 저장한 문서
> .\.venv\Scripts\python.exe run_paper.py "C:\path\report.pdf" --doc-type document
> # PowerPoint를 PDF로 만든 슬라이드
> .\.venv\Scripts\python.exe run_paper.py "C:\path\slides.pdf" --doc-type slides
> ```

## 1. 배경

현재 추출기(Docling)와 validator는 영어 논문을 가정해서 만들어졌습니다.

- `extractor_backends/docling_backend.py`의 `_derive_metadata`는 title / abstract / authors / references를 찾습니다. (논문 전용)
- validator는 "문단이 충분히 길고 줄글이어야 한다"는 가정을 게시 차단 기준으로 사용합니다.

문제는 이 가정이 비논문 문서에서는 **틀린 기준**이 된다는 점입니다. 예를 들어 PowerPoint 슬라이드의 짧은 bullet들은 "깨진 문서"가 아니라 원래 그런 모양인데, 현재 validator는 이를 `fragmentation` FAIL로 막습니다.

## 2. 결정: document profile 개념 도입

파이프라인을 문서 종류별로 통째로 분기하지 않습니다. 대신 `--doc-type` 옵션으로 **프로파일**을 선택하고, 프로파일은 **세 개의 손잡이만** 조정합니다. 추출·번역·게시 본체 로직은 모든 프로파일이 공용으로 씁니다.

| 프로파일 | validator 게이트 | 메타데이터 추출 | OCR |
|---|---|---|---|
| `paper` (기본) | 안전 게이트 + 논문형태 게이트 전부 | title / abstract / authors / references | off |
| `document` (Word) | 안전 게이트만 | 끔 (제목만) | off |
| `slides` (PPT) | 안전 게이트만 (fragmentation 제외) | 끔 | off |
| `scan` (스캔) | 안전 게이트만 (coverage 제외) | 끔 | **on** (※ 아직 미구현, 추후) |

## 3. 핵심 원리: validator 게이트 분리

validator의 검사를 두 부류로 나누는 것이 일반화의 핵심입니다. (이 구분은 `validator/validator.py` 도크스트링이 이미 "Hard Safety Gates" vs "Completeness Gates"로 명명하고 있습니다.)

### 범용 안전 게이트 (Universal Safety Gates) — 항상 ON, 문서 종류 무관

진짜 "깨짐"을 막는 검사입니다. 어떤 문서든 적용합니다.

- `check_katex` — 깨진 수식
- `check_empty_citations` — 빈 인용 `[]`
- `check_tofu` — 깨진 글자 / private-use glyph / 제어문자
- `check_images_present` — 이미지 파일 누락

### 논문형태 게이트 (Paper-shape Gates) — `paper`에서만 ON

문서가 "논문처럼 줄글로 흐른다"는 가정을 검사합니다. 비논문에서는 오탐이 됩니다.

- `check_fragmentation` (`validator/validator.py:174-186`) — 평균 문단 80자 미만 또는 단문(<40자) 비율 50% 초과 시 FAIL. **PPT는 거의 확정적으로 여기서 막힙니다.**
- `check_coverage` (`validator/validator.py:189-216`) — 원본 PDF 대비 추출 문자 커버리지가 60% 미만/130% 초과 시 FAIL. **스캔 PDF는 텍스트가 없어 여기서 막힙니다.**

즉 PPT가 막히는 건 "깨져서"가 아니라 "논문 모양이 아니라서"입니다. 따라서 일반화란 이 논문형태 게이트를 프로파일로 끄고 켜는 것입니다.

## 4. 입력별 현황 (현재 코드 기준)

| 입력 | 현재 결과 | 막히는 진짜 원인 |
|---|---|---|
| 논문 PDF | 잘 됨 | — |
| Word → PDF | 게시는 통과 가능, 구조(abstract/refs)만 어설픔 | 메타데이터 로직이 논문 전용. validator FAIL은 아님 |
| PowerPoint → PDF | `fragmentation` FAIL 거의 확정 | validator의 "논문 모양" 가정 |
| 스캔 / 이미지 PDF | `no_text` 또는 `coverage_low` FAIL | `docling_backend.py`의 `do_ocr=False` |

참고: Docling 메인 추출 루프는 `text / paragraph / list_item / section_header / picture / table / formula` 라벨을 문서 종류와 무관하게 IR 블록으로 만들고, `page_header / page_footer / footnote`는 건너뜁니다. 그래서 텍스트 PDF라면 추출 자체는 대체로 됩니다. 그리고 빈 abstract/authors/references는 크래시가 아니라 그냥 렌더링 안 됨으로 처리됩니다(`publish_notion_layout.py`는 `sections`만 순회).

## 5. 구현 위치 (`document`/`slides` 적용 완료; `scan`은 추후)

| 훅 | 파일 | 상태 | 내용 |
|---|---|---|---|
| CLI 옵션 | `run_paper.py` | ✅ 적용 | `--doc-type` (choices: paper/document/slides, 기본 paper) |
| 게이트 분리 | `validator/validator.py` | ✅ 적용 | `validate(blocks, *, ir, raw_pdf_text, profile="paper")`. `check_fragmentation`은 `no_text`만 항상, 임계값 FAIL은 `paper`에서만. `check_coverage`도 `paper`에서만 |
| 게이트 호출 | `run_paper.py` | ✅ 적용 | 두 `gate()` 호출(추출/게시)에 `args.doc_type` 전달 |
| 메타데이터 | `extractor_backends/docling_backend.py` | ✅ 적용 | `extract(..., doc_type)`. `paper`가 아니면 `_derive_metadata` 건너뛰고 title=파일명, abstract/authors/references=빈 값. IR에 `document_type` 추가 |
| OCR 토글 | `extractor_backends/docling_backend.py` | ⏳ 추후 | `scan` 프로파일에서 `options.do_ocr=True` (모델 다운로드 발생 주의) |
| Notion 렌더링 | `tools/publish_notion_layout.py` | — 변경 없음 | 블록 타입 투명 |

## 6. 보류/추가 검토 사항

- 슬라이드는 "줄글 번역"보다 "슬라이드별 이미지 + 텍스트" 레이아웃이 더 적합할 수 있음 → `slides` 프로파일의 Notion 표현을 별도 검토.
- `scan` 프로파일의 OCR는 Docling OCR 모델 다운로드/성능 비용이 있으므로, 켤 때 사용자에게 명시적으로 알리는 흐름 필요.
- 프로파일을 자동 감지할지(`auto`) 항상 사용자가 지정할지는 추후 결정. 초기 구현은 명시 지정 권장.
