# Phase 1 - 테스트 corpus 구축

목표는 여러 PDF에서 같은 파이프라인이 안정적으로 동작하는지 확인하는 것입니다.

## 해야 할 일

- `tests/run_corpus.py`로 corpus를 순회합니다.
- 각 논문마다 추출, dry-run, validator를 실행합니다.
- 결과를 `baseline_metrics.json`에 저장합니다.
- 기본값으로는 번역을 실행하지 않습니다.

## 성공 기준

- 테스트 PDF가 없으면 건너뜁니다.
- PDF가 있으면 backend 결과와 validator 결과를 기록합니다.
- FAIL이 있으면 전체 실행은 실패 코드로 끝납니다.

## 주의

개인 PDF는 GitHub에 올리지 않습니다. `source.pdf`는 로컬에만 둡니다.
