# Wiki log

## [2026-07-21] ingest | Initial batch: docs/archived + root guides

Ingested all 27 files in `docs/archived/*.md` plus root `README.md`, `SETUP.md`, `INTEGRATION_GUIDE.md`
(and skimmed `CONTRIBUTING.md`), and the top-level layout of `api/`, `backend_python/*`, `frontend/`.
Synthesized into `wiki/architecture.md`, `wiki/pipeline.md`, `wiki/known-issues-history.md`, and
`wiki/project-status.md`. Key finding: the archived docs span two architectures — an abandoned W2D
binary-opcode reverse-engineering pipeline (native C++ extractor + Python coordinate/classification
layer) that was never confirmed working end-to-end despite several docs claiming "production ready" /
"all fixes implemented & tested", and the current DXF-first pipeline (CloudConvert → ezdxf → CAD model →
compliance) that superseded it on 2026-07-13 per `PROJECT_MIGRATION_REPORT.md` and
`MIGRATION_CLEANUP_REPORT.md`. Old W2D code was moved to `backend_python/fallback/w2d/`, not deleted.
No source files were modified; `docs/archived/`, `README.md`, `SETUP.md`, `INTEGRATION_GUIDE.md`, and all
code left untouched.

## [2026-07-21] lint | Code-grounded verification pass

Re-checked the initial doc-only synthesis above against actual current source: read `api/main.py`,
`api/routes.py`, `api/models.py`; skimmed every named `backend_python/` subpackage (`dxf`, `geometry`,
`spatial`, `relations`, `cad`, `compliance`, `regulations`, `rag`, `query`, `entity_store`, `knowledge`,
`dwfx`, `extractor`, `fallback`, `pipeline`) for file listings and top-level defs; ran
`python -m pytest tests -q` from `backend_python/`; ran `git log --oneline -30`; skimmed
`frontend/src`. Confirmed accurate: DXF-first pipeline is genuinely implemented end-to-end
(`process_dwf.py`, `pipeline/processor.py`), repo layout matches architecture.md, `fallback/w2d/` is
dead code with zero live imports elsewhere. Corrected/added: `regulations/` is not a code package (only
an example JSON config — `compliance/rules.py` holds the real rules); a complete, previously
undocumented RAG/query subsystem exists (`backend_python/rag/`, `backend_python/query/`) wired to
`/chat/{job_id}`, `/query/{job_id}`, `/rag/status/{job_id}` (git commit `ee0da9c`); test suite is now
160 passed / 2 failed (both cloudconvert mock-related, not pipeline-correctness) versus the archived
"113 passed, 0 failed" figure; frontend was redesigned (`185b50d`) since the archived docs; git history
is only 5 commits and does not corroborate the detailed multi-day migration timeline in
known-issues-history.md (that history predates this repo's git log). Updated architecture.md,
pipeline.md, project-status.md, known-issues-history.md, and index.md with "Verified against code"
notes and these corrections. No source code, `docs/archived/`, or root guides touched.

## [2026-07-21] lint | Deleted ingested-but-dead raw sources and confirmed-dead code

User asked to delete old/useless files now that this wiki holds the synthesized knowledge. Deleted:
`docs/archived/` (all 25 files — content fully preserved in known-issues-history.md and
project-status.md), `GITHUB_PREP.md` (a stale one-time cleanup checklist describing already-completed
past actions), root `output/` (leftover generated artifacts — SVGs, `decoded_w2d.json`,
`w2d_analysis.json`, etc. — from the old W2D pipeline run), `dwf_extractor_cpp/` (the C++ half of the
abandoned W2D pipeline), `backend_python/fallback/w2d/` (the Python half; confirmed zero live imports
in the prior lint pass above before deletion), and `backend/` (a stray directory containing only an
orphaned `requirements.txt`, unrelated to `backend_python/`). Root `README.md`, `SETUP.md`,
`INTEGRATION_GUIDE.md`, `CONTRIBUTING.md` were kept (live user-facing docs, not just raw ingest
sources) but had their stale references to the deleted paths fixed: `README.md`'s repository-layout
list, `CONTRIBUTING.md`'s C++ build-standards section and its "check docs/archived" pointer (now
points to `wiki/index.md`), and `backend_python/README.md`'s directory-roles/cleanup-policy sections.
Updated `wiki/index.md`'s "Raw sources" section to note the deletion. All deleted paths were tracked
in git except `docs/archived/` and `output/`, which were gitignored and removed directly with `rm -rf`.

## [2026-07-21] ingest | DWG-first pipeline via Aspose.CAD for Python (replaces CloudConvert/DXF)

Implemented the DWG-only extraction pipeline decided earlier in this session (no more DWF upload, no
CloudConvert conversion step). Chose Aspose.CAD for Python (local/in-process) over Aspose.CAD Cloud,
LibreDWG, ACadSharp, and Autodesk Platform Services after researching all five - LibreDWG was ruled out
as "incomplete/unreliable for complex entities" (same failure mode as the old W2D pipeline documented
in known-issues-history.md); ACadSharp requires a .NET interop boundary; APS Design Automation needs a
compiled AutoCAD plugin; Aspose.CAD Cloud reintroduces the same network-dependency architecture
CloudConvert already had. Before writing any integration code, verified Aspose.CAD's actual Python API
by installing `aspose-cad` in this repo's venv and live-introspecting a loaded CadImage (scraped
reference.aspose.com/docs.aspose.com pages were unreliable - some 504'd, and none mentioned the
required `aspose.pycore.cast()` step) - confirmed the entity/layer/block object model is solid and
verified end-to-end including recursive block/INSERT expansion, but found no reliable way to resolve
DWG source units ($INSUNITS-equivalent) via the Python API (documented as a known limitation, geometry
assumes millimeters with an explicit warning rather than a silent guess).

Added `backend_python/dwg/parser.py` (`AsposeDwgParser`, matches the existing `dxf.parser.DXFParser`
protocol) and `backend_python/dwg/pages.py` (`segment_dwg_pages`, groups already-parsed entities by
Aspose's per-entity layout tag instead of re-reading the file). Rewired `process_dwf.py`'s orchestrator
(function renamed `process_dwg`) and `api/routes.py` (`/upload` now requires `.dwg`, `input.dwg` instead
of `input.dwf`, no `converted.dxf` step) to use it. Deleted now-confirmed-dead code this rewrite
orphaned: `backend_python/conversion/` (CloudConvert client), `backend_python/pipeline/processor.py`
(a CloudConvert-based orchestrator scaffold that was already unused before this change - zero live
imports outside its own test), and their tests (`test_cloudconvert.py`, `test_conversion_architecture.py`,
`test_pipeline_architecture.py`, old `test_process_dwf.py`), replacing the latter with
`test_process_dwg.py` and `test_dwg_parser.py`. Left `pipeline/determinism.py`/`compare.py` in place
(self-contained, but confirmed to have been unused-scaffolding even before this change, not something
this change broke) and `dxf/parser.py`/`dxf/pages.py` (ezdxf/DXF path) in place as a secondary/legacy
path no longer in the live flow. Updated frontend upload dropzone/copy (`.dwg` instead of `.dwf`) and
`requirements.txt` (dropped `requests`, now unused; added `aspose-cad`). Verified: full test suite
160/160 passing; ran `process_dwg()` twice against the same fixture and diffed every output file
byte-for-byte (excluding timestamp/absolute-path/timing fields) with zero differences, confirming
determinism holds for the new pipeline. Updated architecture.md and pipeline.md accordingly.


## [2026-07-27] ingest | Relation-graph fix, RAG/Data-Viewer reconciliation, Supabase auth

Ingested three merged commits not yet reflected in the wiki: `c67c9d9` (relation-graph hang/OOM fix +
RAG collection-limit + Data Viewer timeout), `d8d710f` (merge reconciling that fix with a teammate's,
A4ityaMishra's, independent port of the same two production bugs plus a py3.10 `datetime.UTC` fix), and
`766f3a3` (merge bringing all of the above into `main`, which had independently gained a full Supabase
auth layer from `30f3849` that neither prior side had seen). Read the three merge-commit messages and
diff stats (`git show --stat`) rather than the full diffs - sufficient for a synthesis-level wiki entry;
did not re-read `cad/knowledge.py`/`spatial.py`/`topology.py`/`rag/store.py` line-by-line.

Key finding: the relation-graph hang traced to a 1000x unit-scale bug (DWG assumed mm, real file
authored in meters) compounding with a duplicate relation pass and an unbounded dedup cache - fixed with
a bbox NEAR-relation prefilter and `DWF_DWG_ASSUMED_UNIT` override. RAG's Weaviate free-tier
1-collection limit and `/results` payload-size problems were each independently fixed twice (by this
session and by a teammate) and reconciled, keeping the best of both. Auth (JWT via Supabase, `api/auth.py`,
`Depends(get_current_user)` on every route) was added by a teammate on a separate branch and merged in
afterward; flagged as **unverified end-to-end** per the merge commit's own admission (no `SUPABASE_URL`
in that environment - only 401-rejection behavior was confirmed, not a successful authenticated request).

Updated `wiki/pipeline.md` (new relation-graph-fix subsection under section 3, new endpoint rows and an
auth note + a merged-fixes subsection under section 5) and `wiki/index.md` (new "Latest" banner pointing
to this state). Did not touch `wiki/architecture.md` or `wiki/project-status.md` - no structural changes
to repo layout or component boundaries came out of these three commits, just bug fixes and an auth layer
already noted via the endpoint table. No source code touched.
