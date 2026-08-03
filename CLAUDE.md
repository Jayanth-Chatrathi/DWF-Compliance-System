# DWF-Compliance-System

## Start here

At the start of any session in this repo, read `wiki/index.md` first for synthesized project context
before doing other work. It links out to `wiki/architecture.md`, `wiki/pipeline.md`,
`wiki/known-issues-history.md`, and `wiki/project-status.md`.

## wiki/ vs docs/archived/

- `docs/archived/` was **raw historical source material** — implementation reports, fix logs,
  migration reports — ingested into `wiki/` and deleted 2026-07-21. It should not be recreated, and
  nothing in the wiki's citations of it should be treated as a live path. Those documents
  contradicted each other (e.g. a doc claiming a component is "production ready" that a later doc
  reveals never actually worked end-to-end — see `wiki/known-issues-history.md`).
- Root `README.md`, `SETUP.md` and `CONTRIBUTING.md` are **user-facing docs and are maintained** —
  they were rewritten for the DWG-only architecture on 2026-07-28 and should be kept accurate.
  (`INTEGRATION_GUIDE.md` was deleted the same day: it documented integrating the `extractor`
  package, which no longer exists.)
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

## Current known state (as of 2026-07-28)

**The system is DWG-only end to end; there is no CloudConvert and no DWF input path anywhere.**
Two orchestrators exist and are easy to confuse: `backend_python/process_dwg.py` (behind `/upload`,
builds the CAD/knowledge model; migrated to Aspose.CAD on 2026-07-21) and `backend_python/flow/`
(the LangGraph pipeline that renders the compliance report; migrated 2026-07-28). **Both run on an
upload**: `_run_pipeline` calls `process_dwg` with `skip_compliance=True` (its own engine checks
interior egress, a different question) and then `_run_compliance_flow` for the municipal report.
The flow runs in `data/jobs/{job_id}/compliance/` because both write a `run_manifest.json`, and
only `compliance_report.json`/`.pdf` are copied up to where the DB and UI look. A flow failure is
non-fatal — the extraction still completes, the job just has no report.
The flow reads the design via Aspose.CAD (`design/dwg_reader.py`) and the municipal certificates via
`dwg/ole_rasters.py` out of the DWG's embedded OLE objects (`CadOle2Frame.binary_data`), with OCR
by Gemini `gemini-3.1-flash-lite`. There is no native binary to provision — everything installs
from requirements.txt.
`backend_python/conversion/` and `design/dxf_reader.py` are deleted. Suite: 174 passed / 1 skipped
(the skip is a real-DWG integration test, gated on `DWG_TEST_SAMPLE`).

Settings were renamed `DWF_*` -> `DWG_*` on 2026-07-28 (`DWF_DWG_ASSUMED_UNIT` -> `DWG_ASSUMED_UNIT`,
dropping the doubled prefix). Read them through `backend_python/envvars.getenv`, never `os.getenv` —
it keeps the old names working with a deprecation warning, and `tests/test_envvars.py` fails the
build if a call site reverts to a bare `os.getenv` on a renamed variable.

Note the previous version of this section claimed the live architecture was DXF-first via
CloudConvert while `wiki/index.md` claimed DWG-first via Aspose. Both were half true — the
discrepancy was that the two orchestrators had migrated at different times. Check which one you are
looking at before trusting any statement about "the pipeline"; `wiki/pipeline.md` §0 covers the flow
and §1-5 cover `process_dwg.py`.

`backend_python/dwfx/` and `backend_python/extractor/` (the DWF/DWFx readers) were **removed from
git tracking 2026-07-28** along with the W2D-era ad-hoc scripts that read the long-gone `output/`
directory (`verify_enrichment.py`, `generate_svg.py`, `generate_index.py`, `generate_all_svgs.py`,
`cad/integration.py`) and `backend_python/examples/`. An older W2D binary-opcode reverse-engineering
pipeline was migrated away from on 2026-07-13 and removed from git tracking 2026-07-21 — see
`wiki/known-issues-history.md` before assuming anything in `dwf_extractor_cpp/` is part of the live
path. (Corrected 2026-08-03: `analyze_data.py` and `compare_pipeline_runs.py`, both leftover from the
same era and reading the same long-gone `output/` directory, were mistakenly left off this list —
they were only just deleted, not on 2026-07-28. `build_cad_model.py`, `build_relationships.py`, and
`analyze_unknowns.py` are NOT dead despite similar names — they're live standalone CLI wrappers
around `cad.knowledge.KnowledgeBuilder` / `cad.unknowns.analyze_unknowns`, documented in
`backend_python/README.md` and `wiki/pipeline.md`; don't delete them on the assumption they match
this pattern. Also corrected 2026-08-03: despite the dates above, `backend_python/dwfx/`,
`backend_python/extractor/`, `backend_python/conversion/`, `backend_python/examples/`,
`backend_python/fallback/` (including `fallback/w2d/`), and the repo-root `dwf_extractor_cpp/` were
only ever removed from *git tracking* on those dates — the directories themselves lingered on disk
as untracked `__pycache__`/build cruft the whole time, and were only physically deleted 2026-08-03.
If you're checking whether one of these exists, `git ls-files <path>` is the reliable check, not a
plain directory listing.)

Corrections from the 2026-07-21 code-grounded lint pass (see `wiki/log.md`): `backend_python/
regulations/` is not a code package (just an example config; real rules are in `compliance/rules.py`);
a full RAG/chat/query subsystem (`backend_python/rag/`, `backend_python/query/`, endpoints `/chat`,
`/query`, `/rag/status`) exists and is live, added after the archived docs were written and previously
undocumented; this repo's git history is short and predates/doesn't corroborate the detailed
migration timeline in `wiki/known-issues-history.md`. (That pass's test-count note is superseded by
the figure above, and `tests/test_cloudconvert.py` no longer exists.)
