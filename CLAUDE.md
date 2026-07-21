# DWF-Compliance-System

## Start here

At the start of any session in this repo, read `wiki/index.md` first for synthesized project context
before doing other work. It links out to `wiki/architecture.md`, `wiki/pipeline.md`,
`wiki/known-issues-history.md`, and `wiki/project-status.md`.

## wiki/ vs docs/archived/

- `docs/archived/` (plus root `README.md`, `SETUP.md`, `INTEGRATION_GUIDE.md`) are **raw historical
  sources** — implementation reports, fix logs, migration reports, quick references. They are immutable
  input, not maintained going forward, and should not be edited or treated as ground truth on their own:
  several of them contradict each other (e.g. a doc claiming a component is "production ready" that a
  later doc reveals never actually worked end-to-end — see `wiki/known-issues-history.md`).
- `wiki/` is the **synthesized, de-duplicated, contradiction-aware knowledge base** built from those raw
  sources plus a skim of the code layout. It is what should be kept current and consulted first.

## Ingest / query / lint workflow

- **Ingest**: When new raw material shows up (new archived doc, major code change, new subsystem),
  re-read the relevant raw sources and update the affected `wiki/*.md` page(s) rather than creating a
  parallel page. Batch, low-supervision ingests are fine — don't ask before synthesizing, just cite
  sources in the page's YAML frontmatter (`sources:` list of file paths) and note contradictions
  explicitly rather than silently picking one version of the truth.
- **Query**: When answering a question about this project, check `wiki/index.md` and the relevant page
  before re-deriving from `docs/archived/` or code from scratch.
- **Lint**: Periodically check `wiki/*.md` pages still match the current code (folder layout, active vs.
  fallback subsystems) and prune/update stale claims — log this as a `lint` entry.
- **Log format**: every ingest/query/lint action that changes the wiki gets one entry appended to
  `wiki/log.md`, in exactly this format (keep it greppable):

  ```
  ## [YYYY-MM-DD] <ingest|query|lint> | <title>
  ```

  followed by a short prose description of what was read and what was changed.
- **Linking convention**: cross-reference other wiki pages with `[[page-name]]` (no `.md`, no `wiki/`
  prefix) — matches the style already used across `wiki/architecture.md`, `wiki/pipeline.md`,
  `wiki/known-issues-history.md`, `wiki/project-status.md`.

## Current known state (as of the last wiki lint, 2026-07-21)

The active/documented architecture is DXF-first (CloudConvert → ezdxf → CAD model → compliance engine),
now **code-verified**, not just doc-derived — see `wiki/project-status.md`'s "Verified directly against
code" section. An older W2D binary-opcode reverse-engineering pipeline was migrated away from on
2026-07-13 and its code moved to `backend_python/fallback/w2d/` rather than deleted; confirmed dead
(zero live imports) — see `wiki/known-issues-history.md` before assuming anything in
`backend_python/fallback/` or `dwf_extractor_cpp/` is part of the live path.

Corrections from the 2026-07-21 code-grounded lint pass (see `wiki/log.md`): `backend_python/
regulations/` is not a code package (just an example config; real rules are in `compliance/rules.py`);
a full RAG/chat/query subsystem (`backend_python/rag/`, `backend_python/query/`, endpoints `/chat`,
`/query`, `/rag/status`) exists and is live, added after the archived docs were written and previously
undocumented; the test suite is currently 160 passed / 2 failed (2 known failures in
`tests/test_cloudconvert.py`, a mock-object bug, not a pipeline bug); this repo's git history is only 5
commits and predates/doesn't corroborate the detailed migration timeline in
`wiki/known-issues-history.md`.
