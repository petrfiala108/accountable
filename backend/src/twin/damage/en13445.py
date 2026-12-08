"""EN 13445-3 Clause 18 fatigue curves and corrections (FR-25). Constants live in
en13445_data.yaml, never in code (plan decision 6).

Phase 1: one placeholder curve only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, cast

import yaml

DATA_PATH = Path(__file__).with_name("en13445_data.yaml")


@cache
def data() -> dict[str, Any]:
    with DATA_PATH.open("rb") as f:
        return cast(dict[str, Any], yaml.safe_load(f))


@dataclass(frozen=True)
class Curve:
    fat_mpa: float
    n_ref: float
    m: float

    def allowed_cycles(self, range_mpa: float) -> float:
        if range_mpa <= 0.0:
            return math.inf
        return float(self.n_ref * (self.fat_mpa / range_mpa) ** self.m)


def placeholder_curve() -> Curve:
    c = data()["placeholder_curve"]
    return Curve(fat_mpa=float(c["fat_mpa"]), n_ref=float(c["n_ref"]), m=float(c["m"]))
