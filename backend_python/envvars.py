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
