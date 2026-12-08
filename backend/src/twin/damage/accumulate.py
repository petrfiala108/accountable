"""Damage accumulation per location (FR-23..28).

Phase 1: rainflow on sigma_n, Miner's rule with one placeholder curve, no creep.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from twin.damage import rainflow
from twin.damage.en13445 import placeholder_curve
from twin.damage.multiaxial import cycle_range_pa
from twin.model_types import Cycle, DamageResult, StressResult

DAMAGE_ROW_INTERVAL_US = 60_000_000
METHOD = "linear_sum_mvp_approximation"
PAYLOAD_WIDTH = 7  # six stress components + metal temperature


@dataclass(frozen=True)
class LocationDamageState:
    rainflow: rainflow.RainflowState
    fatigue: float
    creep: float
    time_not_assessed_s: float
    last_row_ts_us: int  # -1 before the first row


@dataclass(frozen=True)
class DamageState:
    locations: tuple[LocationDamageState, ...]


def initial_state(n_locations: int) -> DamageState:
    return DamageState(
        locations=tuple(
            LocationDamageState(
                rainflow=rainflow.empty(PAYLOAD_WIDTH),
                fatigue=0.0,
                creep=0.0,
                time_not_assessed_s=0.0,
                last_row_ts_us=-1,
            )
            for _ in range(n_locations)
        )
    )


def step(
    dmg_state: DamageState,
    results: list[StressResult],
    assessed: bool,
    ts_us: int,
    not_assessed_s: float,
) -> tuple[DamageState, list[DamageResult], list[Cycle]]:
    curve = placeholder_curve()
    new_locs = []
    out = []
    cycles: list[Cycle] = []
    for st, res in zip(dmg_state.locations, results, strict=True):
        rf = st.rainflow
        fatigue = st.fatigue
        closed_here: list[Cycle] = []
        if assessed:
            payload = np.append(res.stress_pa, res.metal_temperature_k)
            rf, closed = rainflow.feed(rf, res.sigma_n_pa, ts_us, payload)
            for c in closed:
                rng = float(cycle_range_pa(c.value_a, c.value_b, c.payload_a[:6], c.payload_b[:6]))
                n_allowed = curve.allowed_cycles(rng / 1e6)
                d = 1.0 / n_allowed
                fatigue += d
                closed_here.append(
                    Cycle(
                        location=res.location,
                        ts_a_us=c.ts_a_us,
                        ts_b_us=c.ts_b_us,
                        range_pa=rng,
                        corrected_range_pa=rng,
                        mean_metal_temperature_k=float(0.5 * (c.payload_a[6] + c.payload_b[6])),
                        count=1.0,
                        allowed_cycles=n_allowed,
                        damage=d,
                        plasticity=False,
                    )
                )
        tna = st.time_not_assessed_s + not_assessed_s
        write_row = (
            bool(closed_here)
            or st.last_row_ts_us < 0
            or ts_us - st.last_row_ts_us >= DAMAGE_ROW_INTERVAL_US
        )
        new_locs.append(
            LocationDamageState(
                rainflow=rf,
                fatigue=fatigue,
                creep=st.creep,
                time_not_assessed_s=tna,
                last_row_ts_us=ts_us if write_row else st.last_row_ts_us,
            )
        )
        out.append(
            DamageResult(
                location=res.location,
                fatigue=fatigue,
                creep=st.creep,
                total=fatigue + st.creep,
                time_not_assessed_s=tna,
                residue_estimate=0.0,
                write_row=write_row,
            )
        )
        cycles.extend(closed_here)
    return DamageState(locations=tuple(new_locs)), out, cycles
