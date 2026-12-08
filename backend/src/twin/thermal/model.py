"""1D thermal-hydraulic model.

Phase 1 (walking skeleton): steady counterflow solution with constant heat transfer
coefficients. The tube fluid flows +x from tubesheet A (x = 0); the shell fluid flows -x.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from CoolProp.CoolProp import PropsSI

from twin.config import Geometry
from twin.model_types import FloatArray, LocationBC, ModelInput
from twin.thermal.geometry import ThermalGeometry, derive
from twin.units import ATMOSPHERE_PA

# Phase 1 placeholders, replaced by the correlations in phase 2 (FR-10).
H_TUBE_W_M2K = 3000.0
H_SHELL_W_M2K = 2000.0
WALL_CONDUCTIVITY_W_MK = 45.0  # carbon steel at about 150 C
MIN_FLOW_KG_S = 1e-6
FALLBACK_CP_J_KGK = 4180.0


@dataclass(frozen=True)
class ThermalState:
    tube_k: FloatArray  # shape (segments,), fluid temperature per segment
    shell_k: FloatArray  # shape (segments,)


@dataclass(frozen=True)
class ThermalModel:
    geometry: Geometry
    derived: ThermalGeometry
    location_ids: tuple[str, ...]
    location_segments: tuple[int, ...]


def build(geometry: Geometry) -> ThermalModel:
    return ThermalModel(
        geometry=geometry,
        derived=derive(geometry),
        location_ids=tuple(loc.id for loc in geometry.locations),
        location_segments=tuple(loc.bc.segment for loc in geometry.locations),
    )


def _cp(fluid: str, t_k: float, p_pa: float) -> float:
    try:
        cp = float(PropsSI("C", "T", t_k, "P", max(p_pa, 1000.0), fluid))
    except ValueError:
        return FALLBACK_CP_J_KGK
    return cp if math.isfinite(cp) and cp > 0 else FALLBACK_CP_J_KGK


def overall_ua_w_k(d: ThermalGeometry, h_tube: float, h_shell: float) -> float:
    """UA referred to the outer tube surface, with wall conduction."""
    r_o = 1.0 / h_shell
    r_i = d.tube_outer_diameter_m / (d.tube_inner_diameter_m * h_tube)
    r_w = (
        d.tube_outer_diameter_m
        * math.log(d.tube_outer_diameter_m / d.tube_inner_diameter_m)
        / (2.0 * WALL_CONDUCTIVITY_W_MK)
    )
    return d.outer_area_m2 / (r_o + r_i + r_w)


def counterflow_profile(
    x_m: FloatArray,
    length_m: float,
    ua: float,
    c_tube: float,
    c_shell: float,
    t_tube_in: float,
    t_shell_in: float,
) -> tuple[FloatArray, FloatArray]:
    """Exact steady counterflow temperatures along x for constant UA (effectiveness-NTU)."""
    c_min, c_max = min(c_tube, c_shell), max(c_tube, c_shell)
    ntu = ua / c_min
    cr = c_min / c_max
    if abs(1.0 - cr) < 1e-9:
        eff = ntu / (1.0 + ntu)
    else:
        e = math.exp(-ntu * (1.0 - cr))
        eff = (1.0 - e) / (1.0 - cr * e)
    q = eff * c_min * (t_tube_in - t_shell_in)
    t_shell_out = t_shell_in + q / c_shell
    theta0 = t_tube_in - t_shell_out  # temperature difference at x = 0
    a = ua / length_m
    k = a * (1.0 / c_tube - 1.0 / c_shell)
    if abs(k * length_m) < 1e-12:
        integral = theta0 * x_m
        theta = np.full_like(x_m, theta0)
    else:
        theta = theta0 * np.exp(-k * x_m)
        integral = theta0 * (1.0 - np.exp(-k * x_m)) / k
    tube = t_tube_in - (a / c_tube) * integral
    shell = tube - theta
    return tube, shell


def steady(model: ThermalModel, mi: ModelInput) -> ThermalState:
    d = model.derived
    g = model.geometry
    c_tube = max(mi.tube.flow_kg_s, MIN_FLOW_KG_S) * _cp(
        g.fluids.tube, mi.tube.temperature_k, mi.tube.pressure_pa_abs
    )
    c_shell = max(mi.shell.flow_kg_s, MIN_FLOW_KG_S) * _cp(
        g.fluids.shell, mi.shell.temperature_k, mi.shell.pressure_pa_abs
    )
    ua = overall_ua_w_k(d, H_TUBE_W_M2K, H_SHELL_W_M2K)
    x = np.asarray(d.segment_centres_m, dtype=np.float64)
    tube, shell = counterflow_profile(
        x, d.length_m, ua, c_tube, c_shell, mi.tube.temperature_k, mi.shell.temperature_k
    )
    return ThermalState(tube_k=tube, shell_k=shell)


def initial_state(model: ThermalModel, mi: ModelInput) -> ThermalState:
    return steady(model, mi)


def location_bcs(model: ThermalModel, state: ThermalState, mi: ModelInput) -> list[LocationBC]:
    out = []
    for loc_id, seg in zip(model.location_ids, model.location_segments, strict=True):
        out.append(
            LocationBC(
                location=loc_id,
                tube_temperature_k=float(state.tube_k[seg]),
                tube_htc_w_m2k=H_TUBE_W_M2K,
                shell_temperature_k=float(state.shell_k[seg]),
                shell_htc_w_m2k=H_SHELL_W_M2K,
                tube_pressure_pa_gauge=mi.tube.pressure_pa_abs - ATMOSPHERE_PA,
                shell_pressure_pa_gauge=mi.shell.pressure_pa_abs - ATMOSPHERE_PA,
                tube_pressure_drop_pa=0.0,
                shell_pressure_drop_pa=0.0,
            )
        )
    return out


def step(
    model: ThermalModel, th_state: ThermalState | None, mi: ModelInput, dt_s: float
) -> tuple[ThermalState, list[LocationBC]]:
    """Advance the model by dt_s with the new inputs. Phase 1: steady state at every step."""
    new_state = steady(model, mi)
    return new_state, location_bcs(model, new_state, mi)
