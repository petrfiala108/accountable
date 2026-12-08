"""Stress ROM: Duhamel superposition of precomputed unit-step responses (FR-15..19).

Thermal part, per location and input i (tube / shell fluid temperature):

    window part   sum_k dT_k * G_i(t - t_k)          for changes younger than the window W_i
    settled part  G_i,inf * S_i                      S_i = sum of all older changes

The input is measured from the reference (zero thermal stress) temperature, so steady state
at the first measurement means S_i = T_first - T_ref and an empty window (FR-20 'steady').
Pressure stresses scale linearly with gauge pressure (FR-16).

Phase 1: one flow level (the nearest one in log h), no interpolation between levels.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from twin.model_types import FloatArray, LocationBC, StressResult
from twin.rom.library import RomLibrary
from twin.validity import Flag

N_INPUTS = 2


@dataclass(frozen=True)
class InputWindow:
    event_time_s: FloatArray  # (K,) times of the input changes still inside the window
    event_delta_k: FloatArray  # (K,) size of each change
    settled_k: float  # sum of all changes older than the window, from T_ref
    last_input_k: float  # last input value, absolute


@dataclass(frozen=True)
class LocationRomState:
    windows: tuple[InputWindow, ...]  # one per input


@dataclass(frozen=True)
class RomState:
    first_time_s: float
    locations: tuple[LocationRomState, ...]


def tensor(stress6: FloatArray) -> FloatArray:
    sxx, syy, szz, sxy, syz, sxz = stress6
    return np.array([[sxx, sxy, sxz], [sxy, syy, syz], [sxz, syz, szz]], dtype=np.float64)


def tresca(stress6: FloatArray) -> float:
    eig = np.linalg.eigvalsh(tensor(stress6))
    return float(eig[-1] - eig[0])


def sigma_n(stress6: FloatArray, n: FloatArray) -> float:
    return float(n @ tensor(stress6) @ n)


def interp_response(time_s: FloatArray, g: FloatArray, ages_s: FloatArray) -> FloatArray:
    """Linear interpolation of g (C, T) at ages (K,) -> (C, K). Exact at grid points."""
    nt = time_s.shape[0]
    idx = np.searchsorted(time_s, ages_s, side="right") - 1
    idx = np.clip(idx, 0, nt - 2)
    t0 = time_s[idx]
    t1 = time_s[idx + 1]
    w = np.clip((ages_s - t0) / (t1 - t0), 0.0, 1.0)
    result: FloatArray = g[:, idx] * (1.0 - w) + g[:, idx + 1] * w
    return result


def nearest_level(levels: FloatArray, h: float) -> tuple[int, bool]:
    """Index of the level nearest in log h, and whether h is outside the stored range."""
    logs = np.log(levels)
    lh = math.log(max(h, 1e-12))
    i = int(np.argmin(np.abs(logs - lh)))
    outside = bool(h < levels[0] * (1 - 1e-9) or h > levels[-1] * (1 + 1e-9))
    return i, outside


def initial_state(lib: RomLibrary, bcs: list[LocationBC], time_s: float) -> RomState:
    """'steady' initial state: inputs held at their first values since forever (FR-20)."""
    t_ref = lib.reference_temperature_k
    empty = np.zeros(0, dtype=np.float64)
    locs = []
    for bc in bcs:
        inputs = (bc.tube_temperature_k, bc.shell_temperature_k)
        locs.append(
            LocationRomState(
                windows=tuple(
                    InputWindow(empty, empty, settled_k=v - t_ref, last_input_k=v) for v in inputs
                )
            )
        )
    return RomState(first_time_s=time_s, locations=tuple(locs))


def _advance_window(
    win: InputWindow, value_k: float, time_s: float, window_s: float
) -> InputWindow:
    times = win.event_time_s
    deltas = win.event_delta_k
    delta = value_k - win.last_input_k
    if delta != 0.0:
        times = np.append(times, time_s)
        deltas = np.append(deltas, delta)
    settled = win.settled_k
    n_old = int(np.searchsorted(times, time_s - window_s, side="left"))
    if n_old:
        for d in deltas[:n_old]:  # fixed order -> deterministic
            settled += float(d)
        times = times[n_old:]
        deltas = deltas[n_old:]
    return InputWindow(times, deltas, settled, value_k)


def step(
    lib: RomLibrary, rom_state: RomState, bcs: list[LocationBC], time_s: float
) -> tuple[RomState, list[StressResult]]:
    new_locs = []
    results = []
    for li, (loc_state, bc) in enumerate(zip(rom_state.locations, bcs, strict=True)):
        flags = 0
        ft, out_t = nearest_level(lib.htc_tube_w_m2k[li], bc.tube_htc_w_m2k)
        fs, out_s = nearest_level(lib.htc_shell_w_m2k[li], bc.shell_htc_w_m2k)
        if out_t or out_s:
            flags |= Flag.OUT_OF_ROM_RANGE
        if time_s - rom_state.first_time_s < float(np.max(lib.windows_s[li])):
            flags |= Flag.UNKNOWN_INITIAL_STATE

        inputs = (bc.tube_temperature_k, bc.shell_temperature_k)
        out = np.zeros(7, dtype=np.float64)
        windows = []
        for i in range(N_INPUTS):
            win = _advance_window(
                loc_state.windows[i], inputs[i], time_s, float(lib.windows_s[li, i])
            )
            windows.append(win)
            g = lib.step[li, i, ft, fs]  # (7, T)
            settled_part = g[:, -1] * win.settled_k
            if win.event_time_s.size:
                vals = interp_response(lib.time_s, g, time_s - win.event_time_s)
                out = out + (vals * win.event_delta_k).sum(axis=1) + settled_part
            else:
                out = out + settled_part
        new_locs.append(replace(loc_state, windows=tuple(windows)))

        p = (bc.tube_pressure_pa_gauge, bc.shell_pressure_pa_gauge)
        stress = out[:6] + lib.pressure[li, 0] * p[0] + lib.pressure[li, 1] * p[1]
        membrane = float(lib.pressure_membrane[li, 0] * p[0] + lib.pressure_membrane[li, 1] * p[1])
        results.append(
            StressResult(
                location=bc.location,
                stress_pa=stress,
                metal_temperature_k=lib.reference_temperature_k + float(out[6]),
                membrane_pressure_stress_pa=membrane,
                sigma_n_pa=sigma_n(stress, lib.directions[li]),
                sigma_eq_pa=tresca(stress),
                flags=flags,
            )
        )
    return RomState(first_time_s=rom_state.first_time_s, locations=tuple(new_locs)), results
