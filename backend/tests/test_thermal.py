"""Transient 1D model (FR-9..14, NFR-2): steady state vs effectiveness-NTU, energy balance over
a transient, segment-count convergence, saturation flag, calibration factors, determinism."""

from __future__ import annotations

import copy
import math
from dataclasses import replace
from typing import Any

import numpy as np
import pytest
import yaml

from tests.helpers import EXCHANGER_DIR
from twin.config import Calibration, Geometry, Grade, load_config
from twin.model_types import ModelInput, SideMeasurement
from twin.thermal import model as th
from twin.units import ATMOSPHERE_PA, bar_g_to_pa_abs, c_to_k
from twin.validity import Flag

CONFIG = load_config(EXCHANGER_DIR)
RAW_GEOMETRY: dict[str, Any] = yaml.safe_load((EXCHANGER_DIR / "geometry.yaml").read_text())


def geometry(**changes: Any) -> Geometry:
    """The example geometry with nested changes, e.g. tubes={'passes': 2}."""
    raw = copy.deepcopy(RAW_GEOMETRY)
    for key, value in changes.items():
        if isinstance(value, dict):
            raw[key].update(value)
        else:
            raw[key] = value
    return Geometry.model_validate(raw)


class ConstantFluid:
    """Constant properties (water-like), no saturation: for comparisons with closed forms."""

    def __init__(self, rho: float = 950.0, cp: float = 4200.0, mu: float = 3e-4, k: float = 0.67):
        self.values = (rho, cp, mu, k)

    def saturation_k(self, p_pa: float) -> float | None:
        return None

    def properties(self, p_pa: float, t_k: Any, t_cap_k: float | None) -> Any:
        return tuple(np.full(np.shape(t_k), v) for v in self.values)


def flat_grade() -> Grade:
    g = CONFIG.grade_for("tubes")
    n = len(g.temperature_c)
    return g.model_copy(update={"lambda_w_mk": [45.0] * n, "cp_j_kgk": [500.0] * n})


def constant_model(geom: Geometry) -> th.ThermalModel:
    m = th.build(geom, flat_grade(), CONFIG.calibration)
    return replace(m, tube_fluid=ConstantFluid(), shell_fluid=ConstantFluid(cp=4100.0))


def mi(
    tube_t_c: float = 180.0,
    shell_t_c: float = 95.0,
    tube_flow: float = 12.0,
    shell_flow: float = 30.0,
    tube_p: float = 20.0,
    shell_p: float = 6.0,
    hold_s: float = 0.0,
) -> ModelInput:
    return ModelInput(
        ts_us=0,
        tube=SideMeasurement(tube_flow, bar_g_to_pa_abs(tube_p), c_to_k(tube_t_c)),
        shell=SideMeasurement(shell_flow, bar_g_to_pa_abs(shell_p), c_to_k(shell_t_c)),
        hold_s=hold_s,
    )


def ua_and_rates(model: th.ThermalModel, state: th.ThermalState) -> tuple[float, float, float]:
    c = th.coefficients(model, state, state.inputs, (1.0, 1.0))
    ua = float(np.sum(1.0 / (1.0 / c.g_in + 1.0 / c.g_out)))
    return ua, float(c.c_tube[0]), float(c.c_shell[0])


def eps_counterflow(ntu: float, cr: float) -> float:
    if abs(1 - cr) < 1e-12:
        return ntu / (1 + ntu)
    e = math.exp(-ntu * (1 - cr))
    return (1 - e) / (1 - cr * e)


def eps_one_shell_two_passes(ntu: float, cr: float) -> float:
    """TEMA E shell, 2 tube passes (e.g. Incropera table 11.3)."""
    s = math.sqrt(1 + cr**2)
    e = math.exp(-ntu * s)
    return 2.0 / (1 + cr + s * (1 + e) / (1 - e))


def outlet_effectiveness(
    model: th.ThermalModel, state: th.ThermalState, c_t: float, c_s: float
) -> float:
    t_out, _ = th.outlet_temperatures(model, state)
    t_in, s_in = state.inputs[2], state.inputs[5]
    q = c_t * (t_in - t_out)
    return q / (min(c_t, c_s) * (t_in - s_in))


@pytest.mark.parametrize(
    ("tube_flow", "shell_flow"),
    [(12.0, 30.0), (4.0, 30.0), (12.0, 10.0), (12.0, 12.0 * 4200 / 4100)],
)
def test_steady_counterflow_vs_effectiveness_ntu(tube_flow: float, shell_flow: float) -> None:
    model = constant_model(CONFIG.geometry)
    state = th.steady(model, mi(tube_flow=tube_flow, shell_flow=shell_flow))
    ua, c_t, c_s = ua_and_rates(model, state)
    cmin, cmax = min(c_t, c_s), max(c_t, c_s)
    expected = eps_counterflow(ua / cmin, cmin / cmax)
    got = outlet_effectiveness(model, state, c_t, c_s)
    assert abs(got / expected - 1.0) < 0.01, (got, expected)
    # energy balance at steady state
    t_out, s_out = th.outlet_temperatures(model, state)
    q_t = c_t * (state.inputs[2] - t_out)
    q_s = c_s * (s_out - state.inputs[5])
    assert math.isclose(q_t, q_s, rel_tol=1e-9)


@pytest.mark.parametrize("shell_flow", [30.0, 8.0])
def test_steady_two_passes_vs_effectiveness_ntu(shell_flow: float) -> None:
    model = constant_model(geometry(tubes={"passes": 2}))
    state = th.steady(model, mi(shell_flow=shell_flow))
    ua, c_t, c_s = ua_and_rates(model, state)
    cmin, cmax = min(c_t, c_s), max(c_t, c_s)
    expected = eps_one_shell_two_passes(ua / cmin, cmin / cmax)
    got = outlet_effectiveness(model, state, c_t, c_s)
    assert abs(got / expected - 1.0) < 0.01, (got, expected)


def test_two_passes_outlet_at_inlet_end() -> None:
    model = th.build(geometry(tubes={"passes": 2}), CONFIG.grade_for("tubes"), CONFIG.calibration)
    state = th.steady(model, mi())
    assert model.tube_outlet_cell == 1 * model.derived.segments + 0  # pass 1, segment 0 (x = 0)
    t = state.tube_k
    assert np.all(np.diff(t[0]) < 0)  # pass 0 cools along +x
    # pass 1 starts where pass 0 ends; it may warm up again near x = 0, where the shell fluid has
    # already been heated by pass 0 (temperature cross, normal in a 1-2 exchanger)
    assert t[1, -1] < t[0, -1]


def test_energy_balance_over_transient() -> None:
    """Stored heat change = inflow - outflow, integrated over a transient with steps in
    temperature and flow (constant properties, so enthalpy = cp T exactly)."""
    model = constant_model(CONFIG.geometry)
    state = th.steady(model, mi())
    dt = 0.05

    def stored(s: th.ThermalState, c: th.Coefficients) -> float:
        return float(
            np.sum(c.cap_tube * s.tube_k.ravel())
            + np.sum(c.cap_wall * s.wall_k.ravel())
            + np.sum(c.cap_shell * s.shell_k)
        )

    c0 = th.coefficients(model, state, state.inputs, (1.0, 1.0))
    e0 = stored(state, c0)
    net = 0.0
    prev_flux = None
    for k in range(int(120 / dt)):
        t = k * dt
        inp = mi(
            tube_t_c=180.0 + (40.0 if t > 5 else 0.0) * min(1.0, (t - 5) / 10),
            shell_t_c=95.0 - 10.0 * (t > 60),
            tube_flow=12.0 if t < 30 else 6.0,
        )
        new_state, c = th.advance(model, state, inp, dt)
        t_out, s_out = th.outlet_temperatures(model, new_state)
        flux = new_state.inputs[0] * 4200.0 * (new_state.inputs[2] - t_out) + new_state.inputs[
            3
        ] * 4100.0 * (new_state.inputs[5] - s_out)
        if prev_flux is None:
            t_out0, s_out0 = th.outlet_temperatures(model, state)
            prev_flux = state.inputs[0] * 4200.0 * (state.inputs[2] - t_out0) + state.inputs[
                3
            ] * 4100.0 * (state.inputs[5] - s_out0)
        net += 0.5 * (flux + prev_flux) * dt
        prev_flux = flux
        state = new_state
    e1 = stored(state, th.coefficients(model, state, state.inputs, (1.0, 1.0)))
    assert abs(net) > 1e6  # the transient moved a lot of heat
    assert abs((e1 - e0) - net) < 0.01 * abs(net)


def test_segment_convergence_20_vs_40() -> None:
    m20 = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    locations = copy.deepcopy(RAW_GEOMETRY["locations"])
    for loc in locations:
        if "segment" in loc["bc"]:
            loc["bc"]["segment"] *= 2
    m40 = th.build(
        geometry(segments=40, locations=locations), CONFIG.grade_for("tubes"), CONFIG.calibration
    )
    inp = mi()
    s20 = th.steady(m20, inp)
    s40 = th.steady(m40, inp)
    dt_total = inp.tube.temperature_k - inp.shell.temperature_k
    for a, b in zip(
        th.outlet_temperatures(m20, s20), th.outlet_temperatures(m40, s40), strict=True
    ):
        assert abs(a - b) < 0.01 * dt_total
    for a20, b40 in zip(
        th.location_bcs(m20, s20, inp), th.location_bcs(m40, s40, inp), strict=True
    ):
        assert abs(a20.tube_temperature_k - b40.tube_temperature_k) < 0.01 * dt_total
        assert abs(a20.shell_temperature_k - b40.shell_temperature_k) < 0.01 * dt_total


def test_transient_settles_to_steady_state() -> None:
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    state = th.steady(model, mi())
    target = mi(tube_t_c=200.0, tube_flow=9.0)
    for _ in range(60):
        state, _ = th.step(model, state, target, 60.0)
    ref = th.steady(model, target)
    assert np.allclose(state.tube_k, ref.tube_k, atol=0.02)
    assert np.allclose(state.shell_k, ref.shell_k, atol=0.02)


def test_inlet_step_reaches_first_segment_first() -> None:
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    state = th.steady(model, mi())
    state, bcs = th.step(model, state, mi(tube_t_c=200.0), 1.0)
    rise = state.tube_k[0] - th.steady(model, mi()).tube_k[0]
    assert rise[0] > rise[-1] >= 0.0


def test_phase_change_flag() -> None:
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    # 21.01 bar abs: T_sat = 214.9 C; tubesheet locations see the mean of the first cell,
    # within a fraction of a kelvin of the inlet temperature
    for t_c, expected in ((180.0, False), (208.0, False), (213.0, True)):
        inp = mi(tube_t_c=t_c)
        bcs = th.location_bcs(model, th.steady(model, inp), inp)
        by_id = {bc.location: bool(bc.flags & Flag.PHASE_CHANGE_RISK) for bc in bcs}
        assert by_id["tubesheet_shell"] is expected
    # shell inlet nozzle: 6 bar g, T_sat = 165 C
    inp = mi(shell_t_c=162.0, tube_t_c=200.0)
    bcs = th.location_bcs(model, th.steady(model, inp), inp)
    assert bcs[2].flags & Flag.PHASE_CHANGE_RISK


def test_calibration_factors_per_zone() -> None:
    base = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    cal = Calibration.model_validate(
        {
            "version": 0,
            "date": None,
            "fitted_on": None,
            "valid_range": None,
            "factors": {
                "tube": {"bundle": 1.0, "nozzle": 1.0, "tubesheet": 1.5},
                "shell": {"bundle": 1.0, "nozzle": 0.5, "tubesheet": 1.0},
            },
        }
    )
    scaled = replace(base, calibration=cal)
    inp = mi()
    st = th.steady(base, inp)
    a = {bc.location: bc for bc in th.location_bcs(base, st, inp)}
    b = {bc.location: bc for bc in th.location_bcs(scaled, st, inp)}
    assert math.isclose(
        b["tubesheet_shell"].tube_htc_w_m2k, 1.5 * a["tubesheet_shell"].tube_htc_w_m2k
    )
    assert math.isclose(
        b["shell_inlet_nozzle"].shell_htc_w_m2k, 0.5 * a["shell_inlet_nozzle"].shell_htc_w_m2k
    )
    assert b["shell_body"].tube_htc_w_m2k == a["shell_body"].tube_htc_w_m2k


def test_out_of_calibrated_range_flag() -> None:
    cal = CONFIG.calibration.model_copy(
        update={
            "version": 1,
            "valid_range": Calibration.model_validate(
                {
                    "version": 1,
                    "date": None,
                    "fitted_on": None,
                    "valid_range": {
                        side: {
                            "flow_kg_s": [5.0, 40.0],
                            "pressure_bar_g": [0.0, 25.0],
                            "temperature_c": [50.0, 200.0],
                        }
                        for side in ("tube", "shell")
                    },
                    "factors": CONFIG.calibration.factors.model_dump(),
                }
            ).valid_range,
        }
    )
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), cal)
    for flow, expected in ((12.0, 0), (2.0, int(Flag.OUT_OF_CALIBRATED_RANGE))):
        inp = mi(tube_flow=flow)
        bcs = th.location_bcs(model, th.steady(model, inp), inp)
        assert all(bc.flags & Flag.OUT_OF_CALIBRATED_RANGE == expected for bc in bcs)


def test_nozzle_location_uses_inlet_temperature_and_pipe_flow() -> None:
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    inp = mi(shell_t_c=100.0)
    bcs = th.location_bcs(model, th.steady(model, inp), inp)
    nozzle = bcs[2]
    assert nozzle.location == "shell_inlet_nozzle"
    assert math.isclose(nozzle.shell_temperature_k, c_to_k(100.0))
    assert nozzle.shell_pressure_pa_gauge == pytest.approx(bar_g_to_pa_abs(6.0) - ATMOSPHERE_PA)
    assert nozzle.tube_pressure_drop_pa > 0 and nozzle.shell_pressure_drop_pa > 0


def test_zero_flow_stays_finite() -> None:
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    state = th.steady(model, mi(tube_flow=0.0, shell_flow=0.0))
    for k in range(5):
        state, bcs = th.step(
            model, state, mi(tube_flow=0.0, shell_flow=0.0, tube_t_c=150.0 + k), 1.0
        )
    assert np.all(np.isfinite(th._pack(state)))
    assert all(math.isfinite(bc.tube_htc_w_m2k) and bc.tube_htc_w_m2k > 0 for bc in bcs)


def test_long_gap_hold_equals_hold_then_ramp() -> None:
    """hold_s = 9 over a 10 s step = 9 s at the old inputs, then a 1 s ramp to the new ones."""
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    s0 = th.steady(model, mi())
    a, _ = th.step(model, s0, mi(tube_t_c=200.0, hold_s=9.0), 10.0)
    b, _ = th.step(model, s0, mi(), 9.0)
    b, _ = th.step(model, b, mi(tube_t_c=200.0), 1.0)
    assert np.allclose(th._pack(a), th._pack(b), rtol=0, atol=1e-9)


def test_deterministic() -> None:
    model = th.build(CONFIG.geometry, CONFIG.grade_for("tubes"), CONFIG.calibration)
    runs = []
    for _ in range(2):
        state = th.steady(model, mi())
        for k in range(20):
            state, _ = th.step(
                model, state, mi(tube_t_c=180.0 + 2.0 * k, tube_flow=12.0 - 0.2 * k), 1.0
            )
        runs.append(th._pack(state).tobytes())
    assert runs[0] == runs[1]
