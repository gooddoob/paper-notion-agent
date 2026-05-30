# Collaboration plan — paper → Notion agent

Single source of truth for how we proceed and who does what. Show this to both
Codex and Claude at the start of any session.

## Goal & hard constraints
- Translate English ML papers → Korean → publish to Notion, **generalizing across
  PDF layouts** (not overfit to one paper).
- **No paid translation API.** Use already-subscribed LLMs via CLI (Gemini / Antigravity).
- **A page must pass the validator before publish.** Broken output never goes live.
- **Git**: `main` = working baseline (tag `v1-baseline`). All work on branches
  (current: `redesign/phase0`). **Never commit `.env`.**

## Pipeline
`orchestrator → extractor backend → validator → translation (BatchSize 5) → publish (dry-run → live)`

## Phase roadmap & owners
| Phase | What | Owner |
|---|---|---|
| 0 | validator (safety + completeness) + KaTeX gate + publisher demotion | **Claude — ✅ DONE** |
| 1 | multi-paper test corpus + metrics harness | **Codex** |
| 2 | GROBID + PyMuPDF hybrid backend | code done (plumbing Codex + alignment Claude). **DEFERRED** — needs a GROBID server (Docker/Java), neither installed. Revisit when available. |
| 3 | **Docling backend — now PRIMARY** (pip, no Docker/Java), then Marker | **Codex** implements · **Claude** reviews + owns alignment if needed |
| 4 | common IR adapter stabilization | **Claude** |
| 5 | translation (BatchSize 5) + publish wiring | **Codex** |

Principle: within a phase, **judgment/correctness core = Claude, well-specified
implementation/plumbing = Codex.**

## Cross-cutting rules
- Whoever implements, **the other reviews.**
- **ANY code that touches publish, or changes what counts as a validator FAIL →
  Claude reviews before merge.** (This is the gate that stops broken pages going live.)
- The **validator is the single source of truth** for "is this publishable."
- Inline math: **validated-only** (KaTeX must parse, else demote to plain text).
- Display equations / matrices: **crop image by default** (don't reconstruct LaTeX).

## Codex — your job (current)
1. ✅ Phase 1 (`tests/run_corpus.py`) and Phase 2 GROBID plumbing — done & reviewed.
2. **NOW: Docling backend** — implement `extractor_backends/docling_backend.py` per
   `tests/PHASE3_DOCLING_FOR_CODEX.md` (GROBID parked: no Docker/Java locally).
3. **Reuse, don't reinvent**: validator API (`validator.validator.validate`),
   existing tool CLIs (`RUN_PROMPT.md`). **Do not modify KaTeX/publish-safety logic
   without Claude review.**

## Claude — my job
- Phase 0 ✅, Phase 2 alignment ✅ (synthetic-tested). Next: **review Docling backend**,
  **calibrate alignment when a real backend run lands**, **Phase 4 IR adapter**, plus
  **review of all publish-touching code** and benchmark interpretation / backend pick.

## Current status
Phase 0 ✅ · Phase 1 ✅ · Phase 2 code complete but **NOT validated end-to-end**
(GROBID needs Docker/Java — neither installed).
**PIVOT (decided): evaluate Docling first** — pip-installable, no service. GROBID
parked until a server exists.
**Next action: Codex implements `extractor_backends/docling_backend.py`** per
`tests/PHASE3_DOCLING_FOR_CODEX.md`, scored by `tests/run_corpus.py`. Still needs
more test PDFs (ieee / arxiv / scanned) in `tests/papers/<id>/source.pdf`.
