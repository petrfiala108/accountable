"""Scalar used for cycle counting and the stress range of a cycle (FR-22, FR-24).

Phase 1: the range is the difference of sigma_n at the two turning points.
"""

from __future__ import annotations

from twin.model_types import FloatArray
from twin.rom.convolution import sigma_n

__all__ = ["cycle_range_pa", "sigma_n"]


def cycle_range_pa(
    value_a: float, value_b: float, tensor_a: FloatArray, tensor_b: FloatArray
) -> float:
    return abs(value_a - value_b)
