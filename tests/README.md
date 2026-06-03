# 테스트 corpus

이 폴더는 여러 논문 PDF에서 추출 품질을 비교하기 위한 테스트 harness입니다.

## 목적

- backend별 추출 품질 비교
- validator FAIL/WARN 확인
- 문단 수, media 수, equation 수, coverage 기록
- 특정 논문에만 과적합되는 것을 방지

## 실행

```powershell
.\.venv\Scripts\python.exe tests\run_corpus.py --backend docling
```

PyMuPDF fallback 비교:

```powershell
.\.venv\Scripts\python.exe tests\run_corpus.py --backend pymupdf
```

번역까지 포함:

```powershell
.\.venv\Scripts\python.exe tests\run_corpus.py --backend docling --translate
```

## PDF 파일

실제 논문 PDF는 GitHub에 올리지 않습니다.

각 테스트 논문의 PDF는 다음 위치에 직접 넣어야 합니다.

```text
tests/papers/<paper_id>/source.pdf
```

`source.pdf`는 `.gitignore`에 의해 제외됩니다.
