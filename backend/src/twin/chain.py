"""The calculation chain for one measurement (spec 5.2), with no I/O.

measurement -> quality -> 1D thermal -> stress ROM -> damage -> validity
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from twin import quality
from twin.config import Config
from twin.damage import accumulate
from twin.model_types import (
    STRESS_COMPONENTS,
    Cycle,
    DamageResult,
    LocationBC,
    Measurement,
    SideMeasurement,
    StressResult,
)
from twin.rom import convolution
from twin.rom.library import RomLibrary
from twin.storage.checkpoint import ModelState
from twin.thermal import model as thermal
from twin.units import KELVIN_OFFSET, bar_g_to_pa_abs, c_to_k
from twin.validity import Flag, combine


def row_to_measurement(row: dict[str, Any]) -> Measurement:
    def side(name: str) -> SideMeasurement:
        out_t = row[f"{name}_outlet_temperature_c"]
        out_p = row[f"{name}_outlet_pressure_bar_g"]
        return SideMeasurement(
            flow_kg_s=float(row[f"{name}_flow_kg_s"]),
            pressure_pa_abs=bar_g_to_pa_abs(float(row[f"{name}_pressure_bar_g"])),
            temperature_k=c_to_k(float(row[f"{name}_temperature_c"])),
            outlet_temperature_k=None if out_t is None else c_to_k(float(out_t)),
            outlet_pressure_pa_abs=None if out_p is None else bar_g_to_pa_abs(float(out_p)),
        )

    return Measurement(ts_us=int(row["ts_us"]), tube=side("tube"), shell=side("shell"))


@dataclass(frozen=True)
class StepOutput:
    ts_us: int
    quality_flags: int
    bcs: list[LocationBC]
    stresses: list[StressResult]
    damage: list[DamageResult]
    cycles: list[Cycle]
    flags: list[int]
    utilisation: list[float]


class Chain:
    def __init__(self, config: Config, library: RomLibrary):
        self.config = config
        self.library = library
        self.quality_model = quality.QualityModel(config.sensors, config.geometry.fluids)
        self.thermal_model = thermal.build(
            config.geometry, config.grade_for("tubes"), config.calibration
        )
        self.location_ids = tuple(loc.id for loc in config.geometry.locations)
        grades = [config.grade_for(loc.part) for loc in config.geometry.locations]
        self._rp02 = [
            (
                np.asarray(g.temperature_c, dtype=np.float64),
                np.asarray(g.rp02_mpa, dtype=np.float64),
            )
            for g in grades
        ]
        self._calibration_flags = Flag.UNCALIBRATED if config.calibration.version == 0 else 0

    def rp02_mpa(self, location_index: int, metal_temperature_c: float) -> float:
        t, rp = self._rp02[location_index]
        return float(np.interp(metal_temperature_c, t, rp))

    def step(self, state: ModelState | None, meas: Measurement) -> tuple[ModelState, StepOutput]:
        time_s = meas.time_s
        if state is None:
            q_state = quality.initial_state()
            outcome, mi, q_state = quality.check(self.quality_model, meas, q_state)
            th_state = thermal.initial_state(self.thermal_model, mi)
            bcs = thermal.location_bcs(self.thermal_model, th_state, mi)
            rom_state = convolution.initial_state(self.library, bcs, time_s)
            dmg_state = accumulate.initial_state(len(self.location_ids))
        else:
            outcome, mi, q_state = quality.check(self.quality_model, meas, state.quality)
            dt_s = (meas.ts_us - state.last_ts_us) / 1e6
            th_state, bcs = thermal.step(self.thermal_model, state.thermal, mi, dt_s)
            rom_state = state.rom
            dmg_state = state.damage

        rom_state, stresses = convolution.step(self.library, rom_state, bcs, time_s)
        dmg_state, damage, cycles = accumulate.step(
            dmg_state, stresses, outcome.assessed, meas.ts_us, outcome.not_assessed_s
        )

        input_flags = (Flag.FROM_FLAGGED_INPUT if outcome.blocking else 0) | (
            Flag.GAP_FILLED if outcome.gap_filled else 0
        )
        flags = []
        utilisation = []
        for i, (bc, sr, dr) in enumerate(zip(bcs, stresses, damage, strict=True)):
            flags.append(
                combine(input_flags, bc.flags, sr.flags, dr.flags, self._calibration_flags)
            )
            metal_c = sr.metal_temperature_k - KELVIN_OFFSET
            utilisation.append(sr.sigma_eq_pa / 1e6 / self.rp02_mpa(i, metal_c))

        new_state = ModelState(
            last_ts_us=meas.ts_us,
            quality=q_state,
            thermal=th_state,
            rom=rom_state,
            damage=dmg_state,
        )
        return new_state, StepOutput(
            ts_us=meas.ts_us,
            quality_flags=outcome.signal_flags,
            bcs=bcs,
            stresses=stresses,
            damage=damage,
            cycles=cycles,
            flags=flags,
            utilisation=utilisation,
        )


def result_rows(out: StepOutput) -> list[dict[str, Any]]:
    rows = []
    for bc, sr, flags, util in zip(out.bcs, out.stresses, out.flags, out.utilisation, strict=True):
        row: dict[str, Any] = {
            "location": sr.location,
            "ts_us": out.ts_us,
            "tube_temperature_c": bc.tube_temperature_k - KELVIN_OFFSET,
            "tube_htc_w_m2k": bc.tube_htc_w_m2k,
            "shell_temperature_c": bc.shell_temperature_k - KELVIN_OFFSET,
            "shell_htc_w_m2k": bc.shell_htc_w_m2k,
            "metal_temperature_c": sr.metal_temperature_k - KELVIN_OFFSET,
            "sigma_eq_mpa": sr.sigma_eq_pa / 1e6,
            "sigma_n_mpa": sr.sigma_n_pa / 1e6,
            "utilisation": util,
            "flags": int(flags),
        }
        for name, v in zip(STRESS_COMPONENTS, sr.stress_pa, strict=True):
            row[f"{name}_mpa"] = float(v) / 1e6
        rows.append(row)
    return rows


def cycle_rows(out: StepOutput) -> list[dict[str, Any]]:
    return [
        {
            "location": c.location,
            "ts_a_us": c.ts_a_us,
            "ts_b_us": c.ts_b_us,
            "closed_ts_us": out.ts_us,
            "range_mpa": c.range_pa / 1e6,
            "corrected_range_mpa": c.corrected_range_pa / 1e6,
            "mean_metal_temperature_c": c.mean_metal_temperature_k - KELVIN_OFFSET,
            "count": c.count,
            "allowed_cycles": c.allowed_cycles if np.isfinite(c.allowed_cycles) else None,
            "damage": c.damage,
            "plasticity": c.plasticity,
        }
        for c in out.cycles
    ]


def damage_rows(out: StepOutput) -> list[dict[str, Any]]:
    return [
        {
            "location": d.location,
            "ts_us": out.ts_us,
            "fatigue": d.fatigue,
            "creep": d.creep,
            "total": d.total,
            "time_not_assessed_s": d.time_not_assessed_s,
            "residue_estimate": d.residue_estimate,
        }
        for d in out.damage
        if d.write_row
    ]
