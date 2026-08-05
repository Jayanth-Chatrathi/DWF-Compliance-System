"""Per-storey slices of a finished job's artifacts.

Every artifact the pipeline writes covers the whole sheet, which means every one of them mixes
all the storeys together: `cad_model.json` holds the ground floor's walls and the first floor's
walls in one list, and nothing in the file says which is which. That is fine for a total and
useless for a diagnosis -- a wrong door count cannot be narrowed to a floor, so every
investigation restarts from the whole drawing.

`partition.py` writes `data/jobs/{job_id}/floors/{floor}/` holding the same artifacts filtered to
one storey, plus an `index.json` describing what was produced. See its module docstring for how a
storey is identified and what each file contains.
"""

from .partition import FLOOR_ARTIFACTS, FLOORS_DIRNAME, INDEX_FILENAME, build_floor_artifacts

__all__ = ["build_floor_artifacts", "FLOOR_ARTIFACTS", "FLOORS_DIRNAME", "INDEX_FILENAME"]
