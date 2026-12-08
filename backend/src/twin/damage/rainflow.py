"""Incremental four-point rainflow counting (ASTM E1049-85 rainflow, four-point form; FR-23).

The stack holds the open residue. Its last point is the current extreme, which may still
grow; every earlier point is a confirmed reversal. Feeding a history in pieces gives exactly
the same closed cycles as feeding it at once.

Each stack point carries a payload index so the caller can keep the stress tensor and the
metal temperature at each turning point (needed for the tensor-difference range, FR-24).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from twin.model_types import FloatArray


@dataclass(frozen=True)
class RainflowState:
    value: FloatArray  # (k,) signed scalar at each residue point
    ts_us: FloatArray  # (k,) as float64 holding exact integers (< 2**53)
    payload: FloatArray  # (k, P) data kept with each point (tensor, metal temperature)


@dataclass(frozen=True)
class ClosedCycle:
    ts_a_us: int
    ts_b_us: int
    value_a: float
    value_b: float
    payload_a: FloatArray
    payload_b: FloatArray


def empty(payload_width: int) -> RainflowState:
    return RainflowState(value=np.zeros(0), ts_us=np.zeros(0), payload=np.zeros((0, payload_width)))


def feed(
    state: RainflowState, value: float, ts_us: int, payload: FloatArray
) -> tuple[RainflowState, list[ClosedCycle]]:
    v = [float(x) for x in state.value]
    t = [float(x) for x in state.ts_us]
    p = [row for row in state.payload]
    if len(v) < 2:
        if not v or value != v[-1]:
            v.append(value)
            t.append(float(ts_us))
            p.append(payload)
    else:
        direction = np.sign(v[-1] - v[-2])
        move = value - v[-1]
        if move * direction > 0:  # extends the current extreme
            v[-1], t[-1], p[-1] = value, float(ts_us), payload
        elif move * direction < 0:  # reversal: the last extreme is confirmed
            v.append(value)
            t.append(float(ts_us))
            p.append(payload)

    cycles: list[ClosedCycle] = []
    while len(v) >= 4:
        inner = abs(v[-2] - v[-3])
        if inner <= abs(v[-3] - v[-4]) and inner <= abs(v[-1] - v[-2]):
            cycles.append(
                ClosedCycle(
                    ts_a_us=int(t[-3]),
                    ts_b_us=int(t[-2]),
                    value_a=v[-3],
                    value_b=v[-2],
                    payload_a=p[-3],
                    payload_b=p[-2],
                )
            )
            del v[-3:-1], t[-3:-1], p[-3:-1]
        else:
            break

    width = state.payload.shape[1]
    new_state = RainflowState(
        value=np.asarray(v, dtype=np.float64),
        ts_us=np.asarray(t, dtype=np.float64),
        payload=np.asarray(p, dtype=np.float64).reshape(len(p), width),
    )
    return new_state, cycles


def residue_half_cycles(state: RainflowState) -> list[tuple[int, int]]:
    """Index pairs of consecutive residue points, each counted as a half cycle (FR-26)."""
    return [(i, i + 1) for i in range(len(state.value) - 1)]
