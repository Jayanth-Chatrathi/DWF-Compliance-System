# Backend Python

## Primary Architecture (Current, DWG-only as of 2026-07-28)

```
DWG -> AsposeDwgParser (dwg/parser.py) -> normalized entities -> page segmentation (dwg/pages.py)
    -> geometry normalization -> relation detection -> spatial model -> knowledge model
    -> compliance report
```

There is no CloudConvert and no DXF conversion step in the live path — `dwg/parser.py` reads the
`.dwg` file directly via `aspose-cad` (Aspose.CAD for Python) and produces the same normalized-entity
contract `dxf/parser.py`'s `EzdxfParser` used to, so everything downstream is unchanged.

A second, separate LangGraph pipeline (`flow/`, driven by `run_flow.py` and, on every upload, by
`api/routes.py::_run_compliance_flow`) produces the municipal compliance PDF from the same DWG — see
`wiki/pipeline.md` §0. `process_dwg.py` (the orchestrator below) and `flow/` both run per upload and
are easy to confuse; see `wiki/architecture.md`'s top note.

## Directory Roles

- `dwg/`
  - **Primary ingestion path.** `parser.py` (`AsposeDwgParser`) reads a DWG directly; `pages.py`
    (`segment_dwg_pages`) groups already-parsed entities by layout tag. `ole_rasters.py` extracts
    embedded municipal certificate images from `CadOle2Frame` entities for the compliance flow.
- `dxf/`
  - DXF parser interfaces, normalized entity models, layers, geometry, blocks (`entities.py`,
    `layers.py`, `blocks.py`, `parser.py`, `pages.py`). `dwg/parser.py` reuses these types (they're
    format-agnostic despite the name). `EzdxfParser`/`dxf/pages.py` are no longer called by the live
    orchestrator but remain as a secondary/legacy path.
- `flow/`
  - The LangGraph compliance-report pipeline (`graph.py`, `nodes.py`, `state.py`) — separate from
    `process_dwg.py`. Supporting packages: `design/` (DWG -> `DesignModel` via Aspose),
    `guidelines/` (certificate images -> `PlanningRules` via Gemini vision OCR),
    `compliance/plot_engine.py` (the plot-planning rule engine it actually uses), `report/pdf.py`.
- `cad/`
  - Core reusable CAD domain logic. Classifier, topology, spatial reasoning, evidence/provenance,
    relationship modeling. Built for the earlier W2D pipeline, kept and re-pointed at
    normalized-entity input.
- `geometry/`
  - Geometry normalization (mm conversion, bulge/arc reconstruction). Unchanged by the DWG rewrite.
- `spatial/`
  - Spatial index (`grid` default or `rtree`, see `DWG_SPATIAL_INDEX_BACKEND`) and topology/room
    detection.
- `relations/`
  - Relation detection between entities (connected, intersecting, parallel, perpendicular, near,
    overlaps, contains) -> `relation_graph.json`.
- `knowledge/`, `entity_store/`
  - Higher-level building knowledge model; deterministic UUID entity registry.
- `compliance/`
  - Two engines: `plot_engine.py` (municipal plot-planning rules, used by `flow/`, produces the
    report the app actually shows) and `engine.py` (interior egress rules against the knowledge
    model, currently **disabled** via `skip_compliance=True` — see `wiki/pipeline.md` §4 for why).
- `rag/`, `query/`
  - Retrieval/query layer over the knowledge model, live via `POST /chat/{job_id}`,
    `POST /query/{job_id}`, `GET /rag/status/{job_id}`.
- `floors/`
  - Slices a finished job's artifacts into `data/jobs/{job_id}/floors/{floor}/`, one directory per
    drawn storey, so a wrong count can be narrowed to a floor instead of restarting from the whole
    drawing. Runs after `flow/` (the storey plans are the plot copies it reconciles) and produces
    nothing but a stated reason when there are none. Purely derivative — it filters, it never
    recomputes. Served by `GET /results/{job_id}/floors[/{floor}/{artifact}]`.
- `build_cad_model.py`
  - Standalone CLI: builds a CAD knowledge model from normalized entity JSON input. Not called by
    `process_dwg.py`, but live/tested/documented — don't confuse with genuinely-dead root scripts.
- `build_relationships.py`
  - Standalone CLI: builds entity relationships and provenance traces from CAD model output. Same
    status as above.
- `analyze_unknowns.py`
  - Standalone CLI wrapper around `cad/unknowns.py::analyze_unknowns` (also exercised directly by
    `tests/test_phase135.py`) — live, not dead.
- `pipeline/`
  - `determinism.py`/`compare.py` are standalone tooling with zero live imports from
    `process_dwg.py` (which has its own local `_write_run_manifest`). `pipeline/processor.py` (a
    CloudConvert-based orchestrator scaffold) was deleted 2026-07-21 as dead code.
- `regulations/`
  - **Not a code package** — holds only `ocr_rules.example.json`, a sample config. Real rules are in
    `compliance/rules.py`.
- `schemas/`
  - Reference JSON schemas (documentation only — not imported by any Python code).

### Deleted (do not recreate)

`conversion/` (CloudConvert client), `dwfx/` and `extractor/` (DWF/DWFx readers), `examples/`,
`design/dxf_reader.py`, and the W2D-era ad-hoc scripts (`verify_enrichment.py`, `generate_svg.py`,
`generate_index.py`, `generate_all_svgs.py`, `cad/integration.py`, plus `analyze_data.py` and
`compare_pipeline_runs.py`, removed 2026-08-03) were all deleted once confirmed to have zero live
imports. `fallback/` (including `fallback/w2d/`, the W2D binary reverse-engineering package) and the
repo-root `dwf_extractor_cpp/` were migrated away from on 2026-07-21 but, despite earlier docs
claiming they'd been deleted then, were only ever untracked `__pycache__`/build cruft left on disk —
actually removed 2026-08-03.

## Testing

Run from backend_python:

```bash
export PYTHONPATH=.
python -m pytest tests/ -v --tb=short
```

270 passed / 1 skipped as of 2026-08-03 (the skip is a real-DWG integration test gated on
`DWG_TEST_SAMPLE`).

## Notes

Settings are read through `envvars.getenv`, not `os.getenv` — `DWF_*` variables were renamed `DWG_*`
on 2026-07-28; `getenv()` keeps old names working with a deprecation warning.

For full architecture/pipeline detail, see the repo root's `wiki/` (`wiki/index.md` first).
