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
- fallback/w2d/
  - Isolated legacy W2D reverse-engineering fallback modules.
  - Not part of primary pipeline.

## Cleanup Policy

- W2D reverse-engineering is deprecated as a primary path.
- Experimental W2D opcode/corpus heuristics are isolated under fallback/w2d.
- Active pipeline code must not import from fallback/w2d.

## Testing

Run from backend_python:

```powershell
python -m pytest tests
```

## Notes

If CloudConvert/DXF conversion fails for a document, fallback modules may be used only through explicit fallback workflows.
