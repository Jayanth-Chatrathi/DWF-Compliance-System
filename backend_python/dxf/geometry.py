"""Geometry primitives for normalized DXF entities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional


@dataclass(frozen=True)
class Point2D:
    x: float
    y: float


@dataclass(frozen=True)
class Bounds2D:
    min_x: float
    min_y: float
    max_x: float
    max_y: float


@dataclass(frozen=True)
class LineString2D:
    points: List[Point2D]


@dataclass(frozen=True)
class Circle2D:
    center: Point2D
    radius: float


@dataclass(frozen=True)
class Arc2D:
    center: Point2D
    radius: float
    start_angle_deg: float
    end_angle_deg: float


def bounds_from_points(points: Iterable[Point2D]) -> Optional[Bounds2D]:
    """Return bounding box for points or None for empty input."""
    pts = list(points)
    if not pts:
        return None

    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    return Bounds2D(min_x=min(xs), min_y=min(ys), max_x=max(xs), max_y=max(ys))
