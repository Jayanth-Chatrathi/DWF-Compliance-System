# Backend Python

## Primary Architecture (Current)

DWF -> CloudConvert API -> DXF -> ezdxf parser -> CAD entities -> CAD knowledge model -> compliance engine

## Directory Roles

- conversion/
  - Conversion interfaces and provider stubs for DWF -> DXF.
  - Includes CloudConvert client interface scaffold (not implemented).
- dxf/
  - DXF parser interfaces, normalized entity models, layers, geometry, blocks.
- pipeline/
  - End-to-end orchestrator for conversion -> dxf parse -> CAD knowledge model.
- cad/
  - Core reusable CAD domain logic.
  - Includes classifier, topology, spatial reasoning, evidence/provenance, relationship modeling.
- build_cad_model.py
  - Builds CAD knowledge model from normalized entity JSON input.
- build_relationships.py
  - Builds entity relationships and provenance traces from CAD model output.
- dwfx/
  - Optional container-discovery fallback support.
- extractor/
  - Optional legacy extraction fallback support.

## Cleanup Policy

- W2D reverse-engineering is deprecated and has been removed (was previously isolated under
  fallback/w2d with zero live imports; deleted 2026-07-21 — see wiki/known-issues-history.md).

## Testing

Run from backend_python:

```powershell
python -m pytest tests
```

## Notes

If CloudConvert/DXF conversion fails for a document, fallback modules may be used only through explicit fallback workflows.
