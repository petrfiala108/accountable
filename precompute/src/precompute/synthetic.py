"""Synthetic step-response library (plan decision 2).

Analytic first-order responses G(t) = G_inf * (1 - exp(-t / tau)) per location, input and flow
level, written in the real library format. The walking skeleton and every quick test run on it,
and because the response is analytic the convolution has a closed-form answer.

All numbers are invented. Their only job is to have plausible sizes:
* thermal stress about 1-3 MPa per K, tube and shell inputs of opposite sign (uniform heating
  gives little stress at steady state, as in a real fixed-tubesheet exchanger)
* time constants 20-120 s at design flow, slower at low flow (tau ~ h^-0.5)
* metal temperature weighted by the heat transfer coefficients of the two sides
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from twin.config import Config

from precompute.library import Array, principal_direction, window_lengths, write

SEED = 20261208
H_TUBE_DESIGN_W_M2K = 3000.0  # matches the phase-1 constant in twin.thermal.model
H_SHELL_DESIGN_W_M2K = 2000.0
TUBE_EXPONENT = 0.8  # h ~ flow^0.8 (Dittus-Boelter-like)
SHELL_EXPONENT = 0.6  # h ~ flow^0.6 (cross-flow-like)


def htc_levels(config: Config) -> tuple[Array, Array]:
    g = config.geometry
    tube = np.array(
        [
            H_TUBE_DESIGN_W_M2K * (m / g.design.tube.flow_kg_s) ** TUBE_EXPONENT
            for m in g.flow_levels.tube_kg_s
        ]
    )
    shell = np.array(
        [
            H_SHELL_DESIGN_W_M2K * (m / g.design.shell.flow_kg_s) ** SHELL_EXPONENT
            for m in g.flow_levels.shell_kg_s
        ]
    )
    return tube, shell


def tau_s(tau0: float, h_tube: float, h_shell: float) -> float:
    h_design = 1.0 / (1.0 / H_TUBE_DESIGN_W_M2K + 1.0 / H_SHELL_DESIGN_W_M2K)
    h = 1.0 / (1.0 / h_tube + 1.0 / h_shell)
    return tau0 * math.sqrt(h_design / h)


def parameters(config: Config) -> dict[str, Array]:
    """Deterministic invented parameters per location."""
    rng = np.random.default_rng(SEED)
    n_loc = len(config.geometry.locations)
    tau0 = rng.uniform(20.0, 120.0, size=(n_loc, 2))
    g_tube = np.zeros((n_loc, 6))
    g_shell = np.zeros((n_loc, 6))
    pressure = np.zeros((n_loc, 2, 6))
    membrane = np.zeros((n_loc, 2))
    for li in range(n_loc):
        direction = rng.normal(size=6)
        direction[:3] *= 2.0  # normal components dominate
        direction /= np.linalg.norm(direction)
        magnitude = rng.uniform(1.0, 3.0) * 1e6  # Pa per K
        g_tube[li] = magnitude * direction
        g_shell[li] = -0.9 * g_tube[li] + 0.1 * magnitude * rng.normal(size=6) / 3.0
        for side in range(2):
            hoop = rng.uniform(15.0, 40.0)  # Pa per Pa: about R / t
            pressure[li, side] = [0.5 * hoop, hoop, 0.0, 0.0, 0.0, 0.0]
            membrane[li, side] = hoop
    return {
        "tau0": tau0,
        "g_tube": g_tube,
        "g_shell": g_shell,
        "pressure": pressure,
        "membrane": membrane,
    }


def build_arrays(config: Config) -> tuple[dict[str, Array], Array]:
    """Returns the library arrays and tau (L, 2, Ft, Fs) for the closed-form tests."""
    p = parameters(config)
    h_tube, h_shell = htc_levels(config)
    n_loc = len(config.geometry.locations)
    ft, fs = len(h_tube), len(h_shell)
    tau = np.zeros((n_loc, 2, ft, fs))
    for li in range(n_loc):
        for i in range(2):
            for a in range(ft):
                for b in range(fs):
                    tau[li, i, a, b] = tau_s(p["tau0"][li, i], h_tube[a], h_shell[b])
    # 1 % settling of 1 - exp(-t/tau) at t = tau ln 100; x 1.5 window margin; some slack.
    t_end = math.ceil(float(tau.max()) * math.log(100.0) * 1.5) + 10
    time_s = np.arange(0.0, t_end + 1.0, 1.0)

    step = np.zeros((n_loc, 2, ft, fs, 7, time_s.size))
    for li in range(n_loc):
        for a in range(ft):
            for b in range(fs):
                w_tube = h_tube[a] / (h_tube[a] + h_shell[b])
                finals = (
                    np.append(p["g_tube"][li], w_tube),
                    np.append(p["g_shell"][li], 1.0 - w_tube),
                )
                for i in range(2):
                    shape = 1.0 - np.exp(-time_s / tau[li, i, a, b])
                    step[li, i, a, b] = finals[i][:, None] * shape[None, :]

    arrays: dict[str, Array] = {
        "time_s": time_s,
        "step": step,
        "pressure": p["pressure"],
        "pressure_membrane": p["membrane"],
        "htc_tube_w_m2k": np.tile(h_tube, (n_loc, 1)),
        "htc_shell_w_m2k": np.tile(h_shell, (n_loc, 1)),
        "windows_s": window_lengths(time_s, step),
        "directions": np.array([principal_direction(step[li]) for li in range(n_loc)]),
    }
    return arrays, tau


def build(config: Config, rom_root: Path) -> Path:
    arrays, tau = build_arrays(config)
    return write(
        rom_root / config.rom_dir_name,
        config,
        arrays,
        kind="synthetic",
        extra={
            "synthetic": {
                "form": "G_inf * (1 - exp(-t / tau))",
                "seed": SEED,
                "tau_s": tau.tolist(),
                "note": "Invented responses for tests and the walking skeleton. Not physics.",
            }
        },
    )
