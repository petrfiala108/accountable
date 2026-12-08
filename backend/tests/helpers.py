"""Test helpers: transient generators and an in-memory analytic library."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from twin.rom.library import RomLibrary

REPO_ROOT = Path(__file__).resolve().parents[2]
EXCHANGER_DIR = REPO_ROOT / "data" / "exchanger"
T0 = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)


def measurement(
    k: float,
    tube_t: float = 180.0,
    shell_t: float = 95.0,
    tube_flow: float = 12.0,
    shell_flow: float = 30.0,
    tube_p: float = 20.0,
    shell_p: float = 6.0,
    start: datetime = T0,
) -> dict[str, Any]:
    ts = start + timedelta(seconds=k)
    return {
        "timestamp": ts.isoformat(),
        "tube": {"flow_kg_s": tube_flow, "pressure_bar_g": tube_p, "temperature_c": tube_t},
        "shell": {"flow_kg_s": shell_flow, "pressure_bar_g": shell_p, "temperature_c": shell_t},
    }


def transient(n: int, seed: int = 0, start_k: int = 0) -> list[dict[str, Any]]:
    """A start-up-like transient with noise: enough turning points to close cycles."""
    rng = np.random.default_rng(seed)
    out = []
    for k in range(start_k, start_k + n):
        tube_t = 150.0 + 40.0 * math.sin(k / 40.0) + float(rng.normal(0, 2.0))
        shell_t = 90.0 + 10.0 * math.sin(k / 90.0) + float(rng.normal(0, 1.0))
        flow = 12.0 if (k // 120) % 2 == 0 else 8.0
        out.append(
            measurement(k, tube_t=round(tube_t, 3), shell_t=round(shell_t, 3), tube_flow=flow)
        )
    return out


def analytic_library(
    tau: float = 30.0,
    t_end: int = 400,
    g_tube: tuple[float, ...] = (2e6, 1e6, 0, 0, 0, 0, 0.6),
    g_shell: tuple[float, ...] = (-1.8e6, -0.5e6, 0, 0, 0, 0, 0.4),
    window_s: float | None = None,
    pressure: tuple[float, ...] = (10.0, 20.0, 0, 0, 0, 0),
) -> RomLibrary:
    """One location, one flow level, G(t) = G_inf (1 - exp(-t / tau)) on a 1 s grid."""
    time_s = np.arange(0.0, t_end + 1.0)
    shape = 1.0 - np.exp(-time_s / tau)
    step = np.zeros((1, 2, 1, 1, 7, time_s.size))
    step[0, 0, 0, 0] = np.array(g_tube)[:, None] * shape
    step[0, 1, 0, 0] = np.array(g_shell)[:, None] * shape
    w = window_s if window_s is not None else min(1.5 * tau * math.log(100.0), float(t_end))
    return RomLibrary(
        manifest={"kind": "analytic-test"},
        manifest_bytes=b"{}",
        locations=("loc",),
        reference_temperature_k=293.15,
        time_s=time_s,
        step=step,
        pressure=np.array([[pressure, pressure]], dtype=np.float64),
        pressure_membrane=np.array([[20.0, 20.0]]),
        htc_tube_w_m2k=np.array([[3000.0]]),
        htc_shell_w_m2k=np.array([[2000.0]]),
        windows_s=np.array([[w, w]]),
        directions=np.array([[1.0, 0.0, 0.0]]),
        folder=Path("."),
    )
