"""VLM hybrid room detection package.

Provides CPU-runnable VLM (Qwen2.5-VL via llama-server) integration to
resolve room labels and bounding regions that pure CAD geometry cannot
establish — particularly on double-line-wall drawings where polygonize()
produces zero room polygons.

Design contract
---------------
* CAD geometry is **authoritative** for all dimensions, areas, and measurements.
* The VLM is consulted **only** to map room labels (e.g. "SHOP-01") to spatial
  regions, then the closest CAD polygon is adopted as that room's boundary.
* If the VLM server is unavailable or disabled, every public function returns
  an empty result and the pipeline continues normally (geometry-only path).
"""

from .client import VLMClient, VLMUnavailableError
from .render import render_page_tiles
from .room_detector import detect_rooms_from_image
from .spatial_merger import VLMRoomHint, apply_vlm_hints, merge_vlm_hints

__all__ = [
    "VLMClient",
    "VLMUnavailableError",
    "render_page_tiles",
    "detect_rooms_from_image",
    "VLMRoomHint",
    "apply_vlm_hints",
    "merge_vlm_hints",
]
