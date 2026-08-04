"""Environment-variable access with legacy-name fallback.

The project's tunables were named `DWF_*` back when the input format was DWF. Input has been
DWG-only since 2026-07-28, so they are now `DWG_*`. This module keeps the old names working rather
than breaking every existing local `.env`, and warns once per variable so the rename is visible.

The fallback is not merely a courtesy. A silently-ignored `DWF_DWG_ASSUMED_UNIT` would drop the
drawing back to the default millimetre assumption, which is exactly the 1000x unit-scale bug that
caused the multi-hour hang / ~24GB memory crash documented in `wiki/known-issues-history.md`. A
setting that stops applying without saying so is worse than one that fails loudly.

Remove the legacy mapping (and this module's indirection) once no environment sets `DWF_*`.
"""

from __future__ import annotations

import logging
import os
from typing import Dict, Optional, Set

LOGGER = logging.getLogger(__name__)

# current name -> the pre-2026-07-28 name it replaced
LEGACY_NAMES: Dict[str, str] = {
    "DWG_SPATIAL_INDEX_BACKEND": "DWF_SPATIAL_INDEX_BACKEND",
    "DWG_NORMALIZE_WORKERS": "DWF_NORMALIZE_WORKERS",
    "DWG_ASSUMED_UNIT": "DWF_DWG_ASSUMED_UNIT",  # the old name doubled the format prefix
    "DWG_JOB_TTL_HOURS": "DWF_JOB_TTL_HOURS",
    "DWG_DOMAIN_PROFILE": "DWF_DOMAIN_PROFILE",
    "DWG_DOTENV_OVERRIDE": "DWF_DOTENV_OVERRIDE",
}

_warned: Set[str] = set()


def getenv(name: str, default: Optional[str] = None) -> Optional[str]:
    """`os.getenv` for a project setting, falling back to the variable's former `DWF_*` name."""
    value = os.environ.get(name)
    if value is not None:
        return value

    legacy = LEGACY_NAMES.get(name)
    if legacy is None:
        return default

    value = os.environ.get(legacy)
    if value is None:
        return default

    if legacy not in _warned:
        _warned.add(legacy)
        LOGGER.warning(
            "%s is deprecated and will stop being read; rename it to %s in your .env.", legacy, name
        )
    return value


def reset_warnings() -> None:
    """Clear the once-per-variable warning state (tests only)."""
    _warned.clear()


def load_dotenv(root_dir: Optional["Path"] = None) -> bool:
    """Load the repo-root `.env` into os.environ. Returns True if a file was read.

    This lived privately inside `api/main.py`, so only the API server ever got these settings
    and every CLI entry point ran without them. That is not a cosmetic difference: `.env` carries
    `ASPOSE_CAD_LICENSE_PATH`, and without it Aspose.CAD parses in evaluation mode, which
    silently truncates a drawing to a fraction of its entities (the sample DWG yields 2,175
    instead of 27,971 - and with that little geometry no plot boundary reconciles, so the whole
    measured-compliance path degrades to the annotation-only fallback while reporting success).
    It also carries `DWG_ASSUMED_UNIT`, whose absence is the 1000x unit-scale bug noted above.
    A CLI run and an API run have to see the same settings or they are not the same pipeline.
    """
    from pathlib import Path

    root = Path(root_dir) if root_dir is not None else Path(__file__).resolve().parents[1]
    env_path = root / ".env"
    if not env_path.exists():
        return False

    override_existing = (getenv("DWG_DOTENV_OVERRIDE", "1") or "1").strip().lower() not in {
        "0", "false", "no",
    }

    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        LOGGER.warning("Could not read %s: %s", env_path, exc)
        return False

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and (override_existing or key not in os.environ):
            os.environ[key] = value
    return True
