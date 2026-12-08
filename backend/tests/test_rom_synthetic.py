"""Convolution against closed-form answers (synthetic analytic library)."""

from __future__ import annotations

import math

import numpy as np

from tests.helpers import analytic_library
from twin.model_types import LocationBC
from twin.rom import convolution

T_REF = 293.15


def bc(
    t_tube_k: float, t_shell_k: float, p_tube: float = 0.0, p_shell: float = 0.0
) -> list[LocationBC]:
    return [LocationBC("loc", t_tube_k, 3000.0, t_shell_k, 2000.0, p_tube, p_shell, 0.0, 0.0)]


def closed_form(lib, steps_tube, steps_shell, t):  # type: ignore[no-untyped-def]
    """sum_k dT_k G_inf (1 - exp(-(t - t_k)/tau)); steps as (t_k, dT_k), t_k = -inf for settled."""
    tau = 30.0
    g_last = lib.step[0, :, 0, 0, :, -1]  # (2, 7): the stored settled value G_inf
    g_true = g_last / (1.0 - math.exp(-lib.time_s[-1] / tau))  # amplitude of the analytic form
    out = np.zeros(7)
    for i, steps in enumerate((steps_tube, steps_shell)):
        for tk, d in steps:
            if tk == -math.inf:
                out += d * g_last[i]
            else:
                out += d * g_true[i] * (1.0 - math.exp(-(t - tk) / tau))
    return out


def run(lib, inputs):  # type: ignore[no-untyped-def]
    """inputs: list of (t, T_tube_k, T_shell_k)."""
    t0, a0, b0 = inputs[0]
    state = convolution.initial_state(lib, bc(a0, b0), t0)
    outs = []
    for t, a, b in inputs:
        state, res = convolution.step(lib, state, bc(a, b), t)
        outs.append(res[0])
    return state, outs


def test_step_matches_closed_form() -> None:
    # window long enough that nothing settles: exact on the 1 s grid
    lib = analytic_library(tau=30.0, t_end=400, window_s=400.0)
    inputs = [(float(t), 400.0 if t >= 10 else 300.0, 350.0) for t in range(0, 200)]
    _, outs = run(lib, inputs)
    for t, res in zip(range(200), outs, strict=True):
        steps_t = [(-math.inf, 300.0 - T_REF)] + ([(10.0, 100.0)] if t >= 10 else [])
        steps_s = [(-math.inf, 350.0 - T_REF)]
        ref = closed_form(lib, steps_t, steps_s, float(t))
        got = np.append(res.stress_pa, res.metal_temperature_k - T_REF)
        assert np.allclose(got, ref, rtol=1e-9, atol=1e-6), t


def test_steady_initial_state_is_settled() -> None:
    lib = analytic_library()
    _, outs = run(lib, [(0.0, 400.0, 350.0), (1.0, 400.0, 350.0)])
    g_inf = lib.step[0, :, 0, 0, :, -1]
    ref = (400.0 - T_REF) * g_inf[0] + (350.0 - T_REF) * g_inf[1]
    for res in outs:
        assert np.allclose(res.stress_pa, ref[:6], rtol=1e-12)
        assert math.isclose(res.metal_temperature_k - T_REF, ref[6], rel_tol=1e-12)


def test_settled_sum_equals_full_sum_after_settling() -> None:
    """A change older than the window moves into the settled sum; the result stays close
    (the window ends where the response is within 1 % of its final value)."""
    lib_w = analytic_library(tau=30.0, t_end=400)  # window ~207 s
    lib_full = analytic_library(tau=30.0, t_end=400, window_s=400.0)
    inputs = [(float(t), 400.0 if t >= 5 else 300.0, 350.0) for t in range(0, 300)]
    st_w, out_w = run(lib_w, inputs)
    _, out_f = run(lib_full, inputs)
    assert st_w.locations[0].windows[0].event_time_s.size == 0  # moved to settled
    peak = max(abs(o.stress_pa[0]) for o in out_f)
    for a, b in zip(out_w, out_f, strict=True):
        assert abs(a.stress_pa[0] - b.stress_pa[0]) <= 0.01 * peak


def test_pressure_scaling() -> None:
    lib = analytic_library(pressure=(10.0, 20.0, 0, 0, 0, 0))
    s0 = convolution.initial_state(lib, bc(T_REF, T_REF), 0.0)
    _, r = convolution.step(lib, s0, bc(T_REF, T_REF, p_tube=1e6, p_shell=2e6), 0.0)
    assert np.allclose(r[0].stress_pa, [3e7, 6e7, 0, 0, 0, 0])
    assert r[0].membrane_pressure_stress_pa == 20.0 * 3e6


def test_unknown_initial_state_flag_clears_after_window() -> None:
    from twin.validity import Flag

    lib = analytic_library(tau=10.0, t_end=100)  # window ~69 s
    w = float(lib.windows_s.max())
    inputs = [(float(t), 300.0, 300.0) for t in range(0, 100)]
    _, outs = run(lib, inputs)
    for t, r in enumerate(outs):
        assert bool(r.flags & Flag.UNKNOWN_INITIAL_STATE) == (t < w)
