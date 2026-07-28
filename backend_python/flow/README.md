# DWG → LangGraph compliance flow

A deterministic pipeline that takes an AutoCAD **`.dwg`** drawing, reads the proposed design out of
it, extracts the **municipal planning conditions** from the certificates embedded in the same file,
evaluates one against the other, and renders a fixed-template PDF report.

Everything comes from the one DWG. There is no companion DWF, no DXF intermediate, and no
third-party conversion service.

```
              ┌──────────────┐   ┌───────────────┐   ┌────────────────┐   ┌───────────┐   ┌────────┐
 drawing.dwg ─▶│ read_drawing │─▶ │ parse_design  │─▶ │ extract_rules  │─▶ │ evaluate  │─▶ │ report │─▶ PDF
              └──────────────┘   └───────────────┘   └────────────────┘   └───────────┘   └────────┘
               Aspose.CAD:        Aspose.CAD:         Gemini vision on      plot-planning    reportlab
               embedded OLE       floors, units,      the certificate       rule engine
               certificate imgs   setbacks, uses      images
```

## Usage

```bash
python run_flow.py path/to/drawing.dwg --backend gemini -v
```

```python
from flow import run_flow
final = run_flow("drawing.dwg", backend="gemini")
```

| Artifact | Contents |
|---|---|
| `extraction.json` | the certificate images lifted out of the DWG |
| `design.json` | `DesignModel` — floors, units, areas, setbacks, uses read from the drawing |
| `rules.json` | `PlanningRules` — the municipal conditions read from the certificates |
| `compliance_report.json` | per-rule findings, statuses and confidences |
| `compliance_report.pdf` | the rendered report |
| `run_manifest.json` | input hash + per-artifact hashes |

## Setup

**Gemini** (`--backend gemini`) reads the certificates. Key from `GOOGLE_API_KEY` / `GEMINI_API_KEY`,
`GOOGLE_API_KEY_FILE`, or a gitignored `googleapi.txt`. Model defaults to `gemini-3.1-flash-lite`
(`GEMINI_MODEL`). The default `--backend cache` makes no API calls and reads committed extractions
from `guidelines/seeded/`, so tests and re-runs are offline.

Both the extracted images and the OCR results are content-addressed and cached, so re-running a
drawing costs no API calls and skips the (slow) full-drawing read.

## Where the guidelines come from

The certificates are pasted into the drawing as OLE objects, so they live in `OLE2FRAME` entities —
each embeds an OLE compound document whose `CONTENTS` stream is a complete BMP of the scan.
`dwg/ole_rasters.py` extracts them; Gemini classifies each as a planning-conditions certificate, a
plot certificate, or neither.

Two dead ends worth recording, so nobody re-discovers them:

- `IMAGEDEF` (raster image references) store only an **external filename** — the referenced `.jpg`s
  are not shipped inside the DWG. Same for `PDFDEFINITION` / `PDFUNDERLAY`.
- The raw DWG cannot be byte-scanned for the OLE payloads either: R2004+ compresses the object
  stream, so the compound-document magic appears **zero times** in the file. Aspose decodes the
  section, which is what makes `CadOle2Frame.binary_data` available.

A DWG often embeds the **neighbouring plots'** certificates too, so `guidelines/extractor.py`
collects every certificate and picks the plot certificate whose `plot_no` matches the
planning-conditions certificate rather than the first one it recognizes. The plot number is likewise
reconciled against the certificate (the authoritative source), so a busy site plan that also labels
neighbouring plots does not mislabel the report.

## Determinism

The graph is a linear DAG and each `FlowState` key is written by exactly one node, so no channel
reducers are needed. Every node is pure given its inputs:

- `read_drawing` is content-addressed (same bytes → same cached images).
- `parse_design`, `extract_rules`, `evaluate` are pure with stable ordering.
- The live OCR backend is pinned to `temperature: 0` and cached by image SHA-256, so its output is
  fixed after the first run.

Two independent runs produce **byte-identical** `design.json`, `rules.json` and
`compliance_report.json` (excluding the `generated_at` timestamp); the PDF differs only by its
embedded timestamp. `read_drawing` and `parse_design` both read the same DWG and could run
concurrently — they are sequenced for a reproducible, side-effect-clear run.

## Compliance rules

`compliance/plot_engine.py` evaluates the plot-level planning regime (distinct from the interior
egress checks in `compliance/engine.py`):

| Rule | Checks |
|---|---|
| `R-PLOT-HEIGHT` | Design floors ≤ permitted envelope (e.g. G+M+1) |
| `R-PLOT-USE` | Design uses ⊆ permitted uses |
| `R-PLOT-MEZZ-USE` | Mezzanine is non-residential (flagged for verification if unlabelled) |
| `R-PLOT-SETBACK` | As-drawn setback ≥ required side/rear |
| `R-PLOT-PARKING` | Parking mandatory iff studio units present |
| `R-PLOT-CORRIDOR-FRONTAGE` | Commercial frontage on the commercial corridor |
| `R-PLOT-COVERAGE` | Built-up coverage (informational) |

Every evaluation carries a **method + confidence + recommendation**. The engine never over-claims:
text-derived facts (floors, use) are high-confidence; annotation-derived geometry (setback) is medium
and explicitly flagged for survey verification; anything the drawing does not state (mezzanine use,
parking count) is a `WARNING`, not a silent pass. Add a rule by writing a
`_my_rule(design, rules) -> RuleEvaluation` and appending it in `evaluate_plot_compliance`.

## Modules

| Package | Responsibility |
|---|---|
| `dwg/ole_rasters.py` | DWG → embedded certificate images (`CadOle2Frame.binary_data`) |
| `design/` | DWG → `DesignModel` (`dwg_reader.py` reads it, `annotations.py` analyses it) |
| `guidelines/` | Certificate images → `PlanningRules` (pluggable extraction backends) |
| `compliance/plot_engine.py` | `DesignModel` × `PlanningRules` → `ComplianceReport` |
| `report/` | `ComplianceReport` → fixed-template PDF |
| `flow/` | LangGraph state, nodes, graph, `run_flow()` |

## Limitations

- Design facts are read from **annotation text and dimension measurements**, which is reliable here
  but not a substitute for a dimensioned/surveyed model; setback is the modal as-drawn callout, not a
  measured clear distance. Findings below 70% confidence are marked for verification in the report.
- Mezzanine unit use and parking counts are not stated in the drawing, so they are surfaced as
  verification items rather than asserted.
- The design read covers only geometry actually **placed** in the drawing (model space, the
  paper-space layouts, and the INSERT closure from them). Block definitions that are never inserted
  are ignored: the sample DWG defines 4,012 blocks but places 188, and the remainder was three other
  buildings' floor plans. If a drawing legitimately places several plots' designs, their units would
  still be pooled — there is no per-plot partitioning beyond this.
- DWG source units cannot be resolved through Aspose.CAD's Python API; geometry is assumed to be
  millimetres unless `DWG_ASSUMED_UNIT` says otherwise. See `dwg/parser.py`'s module docstring.
