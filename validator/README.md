# Validator

validator는 Notion에 깨진 결과가 올라가는 것을 막는 품질 게이트입니다.

## 역할

```text
Notion blocks + IR + 원본 PDF 텍스트
  -> 검사
  -> FAIL 또는 WARN 반환
```

FAIL이 하나라도 있으면 live publish를 하지 않는 것이 원칙입니다.

## 주요 검사

- 깨진 inline equation
- 빈 인용
- replacement character
- private-use glyph
- 제어문자
- 이미지 파일 누락
- 문단 파편화
- 원본 PDF 대비 추출 텍스트 커버리지

## 사용 위치

`run_paper.py`는 validator를 두 번 사용합니다.

1. 번역 전 영어 IR 검사
2. 게시 전 한국어 Notion block 검사

첫 번째 gate에서 실패하면 Gemini 번역을 시작하지 않습니다. 두 번째 gate에서 실패하면 Notion 게시를 하지 않습니다.

## 실행 예시

```powershell
.\.venv\Scripts\python.exe -m validator.validator --blocks .\output_adhoc\paper\blocks.json
```

실제 프로젝트 실행에서는 보통 `run_paper.py`가 자동으로 호출합니다.
