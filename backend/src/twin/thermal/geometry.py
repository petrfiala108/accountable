"""Quantities derived from geometry.yaml for the 1D model (SI units)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from twin.config import Geometry


@dataclass(frozen=True)
class ThermalGeometry:
    segments: int
    length_m: float
    tube_count: int
    tube_outer_diameter_m: float
    tube_inner_diameter_m: float
    tube_wall_m: float
    outer_area_m2: float  # total tube outer surface over the heated length
    inner_area_m2: float
    segment_centres_m: tuple[float, ...]


def derive(geometry: Geometry) -> ThermalGeometry:
    n = geometry.segments
    length = geometry.shell.length_mm / 1000.0
    d_o = geometry.tubes.outer_diameter_mm / 1000.0
    wall = geometry.tubes.wall_mm / 1000.0
    d_i = d_o - 2 * wall
    count = geometry.tubes.count
    return ThermalGeometry(
        segments=n,
        length_m=length,
        tube_count=count,
        tube_outer_diameter_m=d_o,
        tube_inner_diameter_m=d_i,
        tube_wall_m=wall,
        outer_area_m2=count * math.pi * d_o * length,
        inner_area_m2=count * math.pi * d_i * length,
        segment_centres_m=tuple((k + 0.5) * length / n for k in range(n)),
    )
