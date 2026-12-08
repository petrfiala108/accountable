"""Data passed between the calculation modules (spec 5.2). SI units inside; every quantity
name carries its unit. Arrays have documented shapes."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

# Order of the six stress tensor components everywhere (library, database, API).
STRESS_COMPONENTS = ("sxx", "syy", "szz", "sxy", "syz", "sxz")
SIDES = ("tube", "shell")
SIGNALS = (
    "tube_flow",
    "tube_pressure",
    "tube_temperature",
    "shell_flow",
    "shell_pressure",
    "shell_temperature",
)


@dataclass(frozen=True)
class SideMeasurement:
    flow_kg_s: float
    pressure_pa_abs: float
    temperature_k: float
    outlet_temperature_k: float | None = None
    outlet_pressure_pa_abs: float | None = None


@dataclass(frozen=True)
class Measurement:
    """One stored measurement in SI units. time_s is seconds since the Unix epoch (UTC)."""

    ts_us: int
    tube: SideMeasurement
    shell: SideMeasurement

    @property
    def time_s(self) -> float:
        return self.ts_us / 1e6


@dataclass(frozen=True)
class ModelInput:
    """What the 1D model is fed after the quality checks (held or interpolated values).

    Between the previous and this input the 1D model ramps the inputs linearly; during the
    first hold_s seconds it holds the previous inputs instead (a gap longer than the limit,
    FR-8)."""

    ts_us: int
    tube: SideMeasurement
    shell: SideMeasurement
    hold_s: float = 0.0


@dataclass(frozen=True)
class LocationBC:
    """Thermal-hydraulic boundary conditions at one critical location (FR-12)."""

    location: str
    tube_temperature_k: float
    tube_htc_w_m2k: float
    shell_temperature_k: float
    shell_htc_w_m2k: float
    tube_pressure_pa_gauge: float
    shell_pressure_pa_gauge: float
    tube_pressure_drop_pa: float
    shell_pressure_drop_pa: float
    flags: int = 0


@dataclass(frozen=True)
class StressResult:
    """ROM output at one location."""

    location: str
    stress_pa: FloatArray  # shape (6,), order STRESS_COMPONENTS
    metal_temperature_k: float
    membrane_pressure_stress_pa: float  # primary membrane stress from pressure (creep, FR-27)
    sigma_n_pa: float  # n^T sigma n (FR-22)
    sigma_eq_pa: float  # Tresca of the current tensor
    flags: int = 0


@dataclass(frozen=True)
class Cycle:
    location: str
    ts_a_us: int
    ts_b_us: int
    range_pa: float
    corrected_range_pa: float
    mean_metal_temperature_k: float
    count: float  # 1.0 for a closed cycle
    allowed_cycles: float
    damage: float
    plasticity: bool


@dataclass(frozen=True)
class DamageResult:
    location: str
    fatigue: float
    creep: float
    total: float
    time_not_assessed_s: float
    residue_estimate: float
    write_row: bool  # a damage row is due (cycle closed, creep added, or 60 s passed)
    flags: int = 0
