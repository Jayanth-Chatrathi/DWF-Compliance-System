"""Bounding-box helpers for spatial indexing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, Tuple


@dataclass(frozen=True)
class Bounds:
    min_x: float
    min_y: float
    max_x: float
    max_y: float

    def intersects(self, other: "Bounds") -> bool:
        return not (
            self.max_x < other.min_x
            or self.min_x > other.max_x
            or self.max_y < other.min_y
            or self.min_y > other.max_y
        )

    def contains(self, other: "Bounds") -> bool:
        return (
            self.min_x <= other.min_x
            and self.min_y <= other.min_y
            and self.max_x >= other.max_x
            and self.max_y >= other.max_y
        )

    def center(self) -> Tuple[float, float]:
        return ((self.min_x + self.max_x) / 2.0, (self.min_y + self.max_y) / 2.0)

    def expanded(self, padding: float) -> "Bounds":
        p = max(0.0, float(padding))
        return Bounds(self.min_x - p, self.min_y - p, self.max_x + p, self.max_y + p)

    def distance_to(self, other: "Bounds") -> float:
        """Minimum Euclidean distance between the two axis-aligned boxes (0.0 if they overlap).

        This is a valid lower bound on the true distance between any shapes enclosed by
        these boxes (a point in each shape can never be closer than the boxes themselves),
        so it is safe to use as a cheap early-reject before exact geometry math - it can
        only prove "definitely too far", never the reverse.
        """
        dx = max(self.min_x - other.max_x, other.min_x - self.max_x, 0.0)
        dy = max(self.min_y - other.max_y, other.min_y - self.max_y, 0.0)
        return (dx * dx + dy * dy) ** 0.5


def bounds_from_entity(entity: Dict[str, Any]) -> Bounds | None:
    geo = entity.get("geometry") or {}
    raw = geo.get("bounding_box")
    if isinstance(raw, dict):
        try:
            return Bounds(
                min_x=float(raw["min_x"]),
                min_y=float(raw["min_y"]),
                max_x=float(raw["max_x"]),
                max_y=float(raw["max_y"]),
            )
        except (KeyError, TypeError, ValueError):
            return None

    points = _collect_entity_points(entity)
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return Bounds(min(xs), min(ys), max(xs), max(ys))


def bounds_from_point(point: Tuple[float, float], radius: float = 0.0) -> Bounds:
    x, y = point
    r = max(0.0, float(radius))
    return Bounds(x - r, y - r, x + r, y + r)


def _collect_entity_points(entity: Dict[str, Any]) -> Iterable[Tuple[float, float]]:
    geo = entity.get("geometry") or {}

    out: list[Tuple[float, float]] = []
    for key in ("start", "end", "center", "insert", "position", "centroid"):
        value = geo.get(key)
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            out.append((float(value[0]), float(value[1])))

    for key in ("vertices", "points"):
        values = geo.get(key)
        if isinstance(values, list):
            for v in values:
                if isinstance(v, (list, tuple)) and len(v) >= 2:
                    out.append((float(v[0]), float(v[1])))
    return out
