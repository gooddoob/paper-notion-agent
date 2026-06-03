# Phase 3 - Docling backend

목표는 Docker나 Java 서버 없이 설치 가능한 Docling을 기본 PDF 추출 backend로 사용하는 것입니다.

## 요구사항

- `docling` 패키지를 사용합니다.
- 출력은 기존 `paper-ir-v2` 스키마를 따라야 합니다.
- 그림, 표, 수식은 asset 파일로 저장합니다.
- validator를 통과해야 합니다.

## 평가 방법

```powershell
.\.venv\Scripts\python.exe tests\run_corpus.py --backend docling
```

PyMuPDF와 비교:

```powershell
.\.venv\Scripts\python.exe tests\run_corpus.py --backend pymupdf
```

## 현재 판단

Docling backend가 Dynamic Window 테스트 논문에서 PyMuPDF보다 훨씬 안정적인 결과를 보였습니다. 따라서 현재 기본 backend로 사용합니다.
