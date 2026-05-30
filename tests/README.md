# tests/papers — multi-paper test corpus

The actual cure for "overfit to one paper." Every change to an extractor backend
or the validator must be run against ALL papers here, not just the one being fixed.

## Layout
```
tests/papers/
  manifest.json          # list of papers + their layout class
  <id>/
    source.pdf           # input (git-ignored if large; keep a fetch note instead)
    output/              # generated IR / translated / blocks (git-ignored)
    baseline_metrics.json# raw validator metrics snapshot (committed)
    golden/              # 1-2 human-eyeballed reference snapshots (committed)
```

## Per-paper metrics (from validator)
- sections > 0
- fragmentation score (sentence-per-paragraph) below threshold
- empty citation count == 0
- broken-hyphen count below threshold
- equation-like fragments not leaking as paragraphs
- KaTeX failures == 0
- token coverage within [low, high] band
- dry-run blocks valid

## Backend benchmark
Run each backend over every paper; pick by **safety + completeness** score
(not safety alone — a backend that drops content scores 'safe').
