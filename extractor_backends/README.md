# 추출 backend

이 폴더는 PDF를 공통 IR JSON으로 바꾸는 backend들을 담고 있습니다.

## 공통 계약

모든 backend는 같은 형태의 IR을 반환해야 합니다.

```text
PDF -> paper-ir-v2 JSON
```

게시기와 번역기는 backend가 무엇인지 몰라도 같은 IR을 처리할 수 있어야 합니다.

## backend 목록

### docling_backend.py

현재 기본 backend입니다.

- Docling으로 PDF 구조를 읽습니다.
- 텍스트, 그림, 표, 수식을 순서대로 IR에 넣습니다.
- 그림/표/수식은 asset PNG로 저장합니다.
- 일반 논문에서 문단 구조가 안정적입니다.

### PyMuPDF fallback

별도 adapter 파일은 두지 않고, `run_paper.py --backend pymupdf`가 기존 `tools/extract_pdf_layout_ir.py`의 `build_ir()`를 직접 호출합니다.

### grobid_backend.py

GROBID와 PyMuPDF를 결합하려던 실험 backend입니다.

GROBID 서버가 필요하므로 기본 흐름에서는 사용하지 않습니다.
