# CloudConvert → LangGraph compliance flow

A deterministic pipeline that takes an AutoCAD drawing (`.dwg` or `.dwf`), converts it to DXF
with **CloudConvert**, reads the proposed design, extracts the **municipal planning conditions
embedded in the drawing**, checks the design against them, and emits a **fixed-template PDF
compliance report**.

This flow is self-contained and independent of the Aspose.CAD path on `main`. It is built on
[LangGraph](https://langchain-ai.github.io/langgraph/) as an explicit, deterministic DAG.

```
                ┌──────────┐   ┌───────────────┐   ┌────────────────┐   ┌───────────┐   ┌────────┐
 drawing.dwg ─▶ │ convert  │─▶ │ parse_design  │─▶ │ extract_rules  │─▶ │ evaluate  │─▶ │ report │─▶ PDF
   / .dwf       └──────────┘   └───────────────┘   └────────────────┘   └───────────┘   └────────┘
                CloudConvert    ezdxf → floors,     certificate raster    plot-planning    reportlab
                DXF + rasters   units, setbacks     → PlanningRules        rules engine     template
```

## Quick start

```bash
cd backend_python
export PYTHONPATH=.                       # Windows PowerShell: $env:PYTHONPATH="."
python run_flow.py "path/to/InitialDesignReport 2.dwf" -v
```

Programmatic:

```python
from flow import run_flow
final = run_flow("drawing.dwg")           # or .dwf
print(final["report"].summary["verdict"]) # COMPLIANT | CONDITIONAL | NON_COMPLIANT
print(final["pdf_path"])
```

Output (per job, under `data/jobs/<name>-<sha8>/`):

| Artifact | Contents |
|---|---|
| `conversion.json` | CloudConvert result: the vector DXF + raster sidecar paths |
| `design.json` | Design read from the DXF (floors, units, areas, setbacks, uses) |
| `rules.json` | Municipal `PlanningRules` extracted from the certificate |
| `compliance_report.json` | Per-rule evaluations + verdict |
| `compliance_report.pdf` | The fixed-template report |
| `run_manifest.json` | SHA-256 of every artifact for reproducibility |

## CloudConvert setup

The key needs the **`task.read`** and **`task.write`** scopes (a scopeless key fails with
`FORBIDDEN "Invalid scope(s) provided"`). Provide it via any of:

- `CLOUDCONVERT_API_KEY` env var, or
- a file named in `CLOUDCONVERT_API_KEY_FILE`, or
- a `cloudconvertapi.txt` in the working directory (gitignored).

Conversions are **cached by input SHA-256** under `data/cc_cache/`, so a given drawing is
converted exactly once (1 credit) and every later run is free and offline.

## Guideline extraction backends

The planning conditions live as **scanned Arabic government e-certificates** embedded in the
drawing (CloudConvert emits them as raster sidecars). `guidelines/extractor.py` turns a
certificate raster into structured rules, content-addressed by image SHA-256:

- **`cache`** (default): reads committed seed extractions from `guidelines/seeded/<sha16>.json`
  plus any runtime cache in `data/cc_cache/`. Deterministic, no network, no extra key.
- **`gemini`** (implemented, `guidelines/gemini.py`): live Gemini vision (default
  `gemini-3.1-flash-lite`, override via `GEMINI_MODEL`). Classifies and extracts each raster at
  `temperature=0`; results (incl. "other" negatives) cache to `data/cc_cache/<sha>.json`, so the
  first run makes a few calls (it early-exits once both certificates are found) and later runs are
  free and deterministic. Needs `GOOGLE_API_KEY` (or a `googleapi.txt`). Run:
  `python run_flow.py drawing.dwf --backend gemini`.
  - Two Gemini-3.x gotchas handled here: it uses `thinkingConfig.thinkingLevel` (not the 2.x
    `thinkingBudget`) — left at default it "thinks" for 100 s+ on this task; and
    `responseSchema`-constrained decoding of a large object is ~10× slower than plain JSON, so the
    output shape is pinned in the prompt and validated/coerced in code instead.
- **`openai` / `anthropic` / `tesseract`**: not wired — `_live_extract` raises with the contract
  to implement (mirror `gemini.py`).

To use the offline `cache` backend on a **new** drawing: run once with `--backend gemini` to
populate the cache, or read the certificate raster and drop a
`guidelines/seeded/<first16-of-sha>.json` following the schema in the existing seed files.

## DWG vs DWF — where the guidelines come from

The **design** is read from whatever you pass (`.dwg` or `.dwf`). The **guidelines** are read
from the municipal certificate rasters, which only a *plotted* file exposes cleanly:

- A **`.dwf`** (plotted) embeds the certificates as high-resolution raster sidecars — CloudConvert
  extracts them and Gemini reads them. Single file: `run_flow.py drawing.dwf --backend gemini`.
- A source **`.dwg`** typically stores the certificates as **low-resolution OLE previews**
  (~220×302 px, not OCR-able) and `dwg→dxf` emits no cert rasters at all — though its geometry is
  richer for reading the design.

So for a DWG, read the design from the DWG and the guidelines from its plotted DWF:

```bash
python run_flow.py DWG_SAMPLE.dwg --guidelines "InitialDesignReport 2.dwf" --backend gemini
```

The plot number is reconciled against the certificate (the authoritative source), so a busy site
plan that also labels neighbouring plots does not mislabel the report.

## Determinism

The user's requirement was a **deterministic flow**. Every node is pure given its inputs:

- `convert` is content-addressed (same bytes → same cached DXF/rasters).
- `parse_design`, `extract_rules`, `evaluate` are pure functions with stable ordering.
- The only non-pure element (a live OCR backend, if wired) is pinned to temp=0 and cached by
  image SHA, so its output is fixed after the first run.

Verified: two independent runs produce **byte-identical** `design.json`, `rules.json`, and
`compliance_report.json` (excluding the `generated_at` timestamp). The PDF differs only by its
embedded timestamp.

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

Every evaluation carries a **method + confidence + recommendation**. The engine never
over-claims: text-derived facts (floors, use) are high-confidence; annotation-derived geometry
(setback) is medium and explicitly flagged for survey verification; anything the drawing does not
state (mezzanine use, parking count) is a `WARNING`, not a silent pass. Add a rule by writing a
`_my_rule(design, rules) -> RuleEvaluation` and appending it in `evaluate_plot_compliance`.

## Modules

| Package | Responsibility |
|---|---|
| `conversion/` | CloudConvert client + input-hash cache |
| `design/` | DXF → `DesignModel` (annotation analysis) |
| `guidelines/` | Certificate rasters → `PlanningRules` (pluggable extraction) |
| `compliance/plot_engine.py` | `DesignModel` × `PlanningRules` → `ComplianceReport` |
| `report/` | `ComplianceReport` → fixed-template PDF |
| `flow/` | LangGraph state, nodes, graph, `run_flow()` |

## Limitations

- Design facts are read from **annotation text**, which is reliable here but not a substitute for
  a dimensioned/surveyed model; setback is the modal as-drawn callout, not a measured clear
  distance. Findings below 70% confidence are marked for verification in the report.
- Mezzanine unit use and parking counts are not stated in the drawing, so they are surfaced as
  verification items rather than asserted.
- The report is an **automated engineering aid, not an official municipal determination.**
