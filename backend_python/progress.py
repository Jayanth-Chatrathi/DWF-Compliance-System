"""Shared progress-heartbeat helper for long-running, index-accelerated passes.

Every O(n) pass that replaced an O(n^2)/O(n*m) nested loop (cad/spatial.py,
cad/topology.py, spatial/graph.py, spatial/rooms.py) uses this so the pipeline
emits live processed/total/rate events instead of going silent for the whole
stage - see relations/engine.py's build_graph_with_progress for the pattern
this generalizes.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional

ProgressCallback = Callable[[Dict[str, Any]], None]


class Heartbeat:
    """Rate-limits progress emission to at most once per `interval` seconds,
    plus always on the final item, so slow passes stream live counters without
    flooding the event log on every single iteration."""

    def __init__(
        self,
        total: int,
        callback: Optional[ProgressCallback],
        interval: float = 1.5,
        label: str = "processing",
    ) -> None:
        self.total = max(0, int(total))
        self.callback = callback
        self.interval = interval
        self.label = label
        self.processed = 0
        self._started = time.perf_counter()
        self._next_emit = self._started + interval

    def tick(self, amount: int = 1, **extra: Any) -> None:
        self.processed += amount
        if self.callback is None:
            return
        now = time.perf_counter()
        is_last = self.total > 0 and self.processed >= self.total
        if now < self._next_emit and not is_last:
            return
        self._next_emit = now + self.interval
        self._emit(now, **extra)

    def finish(self, **extra: Any) -> None:
        if self.callback is None:
            return
        self._emit(time.perf_counter(), phase="complete", **extra)

    def _emit(self, now: float, **extra: Any) -> None:
        elapsed = max(now - self._started, 1e-9)
        payload: Dict[str, Any] = {
            "phase": extra.pop("phase", "processing"),
            "label": self.label,
            "processed": self.processed,
            "total": self.total,
            "processed_pct": round((self.processed / self.total) * 100.0, 2) if self.total else 100.0,
            "elapsed_seconds": round(elapsed, 3),
            "items_per_second": round(self.processed / elapsed, 2),
        }
        payload.update(extra)
        self.callback(payload)  # type: ignore[misc]
