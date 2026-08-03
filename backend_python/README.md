# Backend Python

## Primary Architecture (Current)

DWG-only, end to end — no CloudConvert, no DXF/DWF conversion step, no fallback readers. Two
orchestrators live under `api/routes.py` and both run on every `/upload`:

- `process_dwg.py` — reads the DWG via Aspose.CAD, builds the CAD/knowledge model
  (`cad/`, `entity_store/`, `knowledge/`, `relations/`, `spatial/`, `dxf/`, `dwg/`,
  `geometry/`).
- `flow/` — a LangGraph pipeline that reads the design (`design/`) and municipal
  certificates (`dwg/ole_rasters.py`, OCR via Gemini) to render the compliance report
  (`compliance/`, `report/`).

See the root `CLAUDE.md` and `wiki/pipeline.md` for the full pipeline writeup — this file only
covers what lives directly under `backend_python/`.

## Directory Roles

- `cad/` — core reusable CAD domain logic: classifier, topology, spatial reasoning,
  evidence/provenance, relationship modeling, `unknowns.py`.
- `compliance/` — the compliance rule engine (`rules.py`) and `engine.py` that the LangGraph
  flow calls into.
- `design/` — reads the design (`dwg_reader.py`) and site geometry for the compliance flow.
- `dwg/` — DWG-specific parsing helpers, including `ole_rasters.py` (reads embedded municipal
  certificates out of the DWG's OLE2FRAME entities).
- `dxf/` — DXF parser, entity models, layers, geometry, page segmentation — used by
  `process_dwg.py` for the CAD/knowledge-model side, independent of the DWF/DXF-conversion
  path (that path no longer exists).
- `entity_store/`, `knowledge/`, `relations/`, `spatial/`, `geometry/` — CAD knowledge-model
  build stages consumed by `process_dwg.py`.
- `flow/` — the LangGraph compliance-report pipeline (`graph.py`, `nodes.py`).
- `guidelines/` — planning-rule OCR extraction (`extractor.py`) used by the compliance flow.
  Unrelated to any DWF/DXF extractor — name collision only.
- `rag/` — the RAG/chatbot subsystem: `ingester.py`, `chunker.py`, `store.py` (Weaviate),
  `engine.py` (query answering). Imported directly by `api/routes.py`.
- `report/` — compliance PDF rendering (ReportLab).
- `query/` — structured entity query support.
- `regulations/` — a single example OCR-rules JSON config, not an importable package.
- `schemas/` — reference JSON schemas (documentation, not imported by any Python code).
- `domain_profiles.py` — resolves per-jurisdiction rule profiles; imported by `cad/classifier.py`
  and `compliance/`.
- `envvars.py` — the only sanctioned way to read `DWG_*`/legacy `DWF_*` env vars (see root
  `CLAUDE.md`). Never call `os.getenv` directly for a renamed variable.
- `analyze_unknowns.py` — standalone manual CLI over `cad/unknowns.py`; not wired into any
  automated path, kept for ad hoc debugging.
- `run_flow.py` — manual entry point to run the LangGraph compliance flow directly.

## Testing

Run from `backend_python`:

```powershell
..\.venv\Scripts\python -m pytest tests
```

## Notes

There is no fallback/legacy extraction path anymore. If DWG reading or the compliance flow
fails, the job either fails outright (extraction) or completes with no compliance report (flow
failure is non-fatal by design — see `CLAUDE.md`).
