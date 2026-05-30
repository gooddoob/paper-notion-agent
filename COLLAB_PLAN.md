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
| 2 | GROBID + PyMuPDF hybrid backend | **alignment algorithm = Claude** · service/TEI/crop plumbing = Codex |
| 3 | Docling, then Marker evaluation | **Codex** |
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

## Codex — your job (start here)
1. **Phase 1**: build `tests/run_corpus.py` exactly per `tests/PHASE1_FOR_CODEX.md`.
2. Then **Phase 2 plumbing**: GROBID service + TEI parsing + PyMuPDF crop. Claude
   supplies the paragraph↔rect alignment logic — wire to it, don't invent it.
3. **Reuse, don't reinvent**: validator API (`validator.validator.validate`),
   existing tool CLIs (`RUN_PROMPT.md`). **Do not modify KaTeX/publish-safety logic
   without Claude review.**

## Claude — my job
- Phase 0 ✅. Next: **Phase 2 alignment algorithm**, **Phase 4 IR adapter**, plus
  **review of all publish-touching code** and benchmark interpretation / backend pick.

## Current status
Phase 0 complete & committed on `redesign/phase0`.
**Next action: Codex starts Phase 1** — needs test PDFs at `tests/papers/<id>/source.pdf`
(ieee / arxiv / scanned), plus the existing mdpi_dmd (good) and dynamic_window (bad).
