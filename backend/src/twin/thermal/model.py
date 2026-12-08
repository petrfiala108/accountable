"""Transient 1D thermal-hydraulic model (FR-9..14).

Cells
-----
* tube fluid: N segments per tube pass (P passes); pass p flows +x when p is even, -x when odd
* tube wall: one cell per tube-fluid cell
* shell fluid: N segments, flowing from the shell inlet nozzle to the outlet nozzle (+x or -x)

Each fluid cell's state is its outlet temperature. Heat flows to the wall with a conductance G
(film plus half the wall resistance) driven by a weighted mean of the cell's inlet and outlet
temperatures, w T_up + (1 - w) T_own, with w = 1/NTU - 1/(e^NTU - 1). That weight is the mean
of the exponential profile at a uniform wall temperature: it tends to 1/2 (trapezoidal) for a
small cell NTU and to 0 (fully mixed) for stagnant flow, so the scheme is second order in the
normal range and stays stable at zero flow. Steady state with 20 segments agrees with
effectiveness-NTU to well under 1 % (tests/test_thermal.py).

Integration
-----------
Fluid properties (CoolProp AbstractState, FR-11) and heat transfer coefficients (FR-10) are
evaluated once per step at the start-of-step temperatures. With them frozen, the energy
balances are linear: dT/dt = A T + B u(t), with u the inlet temperatures. u is linear in time
over the step (first-order hold = linear interpolation of the inputs, FR-8), so the step is
solved exactly with one matrix exponential of the augmented system. This replaces the BDF
solver of plan decision 5: it has no tolerances and no adaptive steps, so results do not
depend on solver settings or batch boundaries (NFR-5).

Model limits: no heat loss to ambient, no heat capacity of the shell, channel or tubesheet,
no longitudinal conduction, single-phase flow only (PHASE_CHANGE_RISK flags the limit).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any

import CoolProp.CoolProp as CP
import numpy as np
from CoolProp.CoolProp import AbstractState
from scipy.linalg import expm

from twin.config import (
    Calibration,
    CalibrationFactors,
    Geometry,
    Grade,
    NozzleRef,
    ZoneFactors,
)
from twin.model_types import FloatArray, LocationBC, ModelInput, SideMeasurement
from twin.thermal import correlations as corr
from twin.thermal.geometry import ThermalGeometry, derive
from twin.units import ATMOSPHERE_PA, KELVIN_OFFSET, bar_g_to_pa_abs, c_to_k
from twin.validity import Flag

PHASE_CHANGE_MARGIN_K = 5.0  # FR-14
SATURATION_CLAMP_K = 0.5  # liquid properties are evaluated at most this far below saturation
H_MIN_W_M2K = 100.0  # stagnant fluid: free convection, order of magnitude (keeps A regular)
STEADY_ITERATIONS = 4  # property updates in the steady solve (fixed count: deterministic)
STEADY_MIN_FLOW_SHARE = 1e-3  # steady solve: flow floored at this share of the design flow
NOZZLE_LENGTH_DIAMETERS = 10.0  # developing-flow length used for the nozzle Hausen term

UNCALIBRATED = Calibration(
    version=0,
    date=None,
    fitted_on=None,
    valid_range=None,
    factors=CalibrationFactors(
        tube=ZoneFactors(bundle=1.0, nozzle=1.0, tubesheet=1.0),
        shell=ZoneFactors(bundle=1.0, nozzle=1.0, tubesheet=1.0),
    ),
)

# Order of the six model inputs kept in the state for the first-order hold.
INPUT_FIELDS = ("tube_flow", "tube_p", "tube_t", "shell_flow", "shell_p", "shell_t")


@dataclass(frozen=True)
class ThermalState:
    tube_k: FloatArray  # (P, N) tube fluid, outlet temperature of each cell; N along +x
    wall_k: FloatArray  # (P, N) tube wall
    shell_k: FloatArray  # (N,) shell fluid, outlet temperature of each cell
    inputs: FloatArray  # (6,) last model inputs in SI, order INPUT_FIELDS


class Fluid:
    """Fluid properties from CoolProp (FR-11), one AbstractState per side."""

    def __init__(self, name: str):
        self.name = name
        self._state: Any = AbstractState("HEOS", name)
        self._t_min = float(self._state.Tmin()) + 0.5
        self._t_max = float(self._state.Tmax()) - 0.5

    def saturation_k(self, p_pa: float) -> float | None:
        """Saturation temperature at p, or None above the critical pressure."""
        try:
            self._state.update(CP.PQ_INPUTS, p_pa, 0.0)
        except ValueError:
            return None
        return float(self._state.T())

    def properties(
        self, p_pa: float, t_k: FloatArray, t_cap_k: float | None
    ) -> tuple[FloatArray, FloatArray, FloatArray, FloatArray]:
        """(rho, cp, mu, k) at each temperature. Temperatures are clamped to the fluid's range
        and, for a liquid, below saturation (the result is then flagged PHASE_CHANGE_RISK)."""
        hi = self._t_max if t_cap_k is None else min(self._t_max, t_cap_k)
        temps = np.clip(t_k, self._t_min, hi)
        out = np.empty((4, temps.size))
        st = self._state
        for i, t in enumerate(temps.ravel()):
            st.update(CP.PT_INPUTS, p_pa, float(t))
            out[0, i] = st.rhomass()
            out[1, i] = st.cpmass()
            out[2, i] = st.viscosity()
            out[3, i] = st.conductivity()
        shape = t_k.shape
        return (
            out[0].reshape(shape),
            out[1].reshape(shape),
            out[2].reshape(shape),
            out[3].reshape(shape),
        )


@dataclass(frozen=True)
class LocationRef:
    id: str
    zone: str  # bundle | nozzle | tubesheet
    x_m: float  # position along the exchanger (fluid temperatures are interpolated here)
    segment: int  # x segment for the non-nozzle side (and both sides without a nozzle)
    tube_pass: int
    nozzle_side: str | None  # tube | shell for a nozzle location
    nozzle_role: str | None  # inlet | outlet
    nozzle_diameter_m: float


@dataclass(frozen=True)
class ThermalModel:
    geometry: Geometry
    derived: ThermalGeometry
    tube_fluid: Fluid
    shell_fluid: Fluid
    wall_t_k: FloatArray  # wall material tables (tubes grade)
    wall_lambda: FloatArray
    wall_cp: FloatArray
    wall_rho: float
    calibration: Calibration
    locations: tuple[LocationRef, ...]
    up_tube: Any  # (P*N,) int index of the upstream state, -1 = tube inlet
    up_shell: Any  # (N,) int index of the upstream state, -1 = shell inlet
    tube_outlet_cell: int  # flat tube-cell index of the tube outlet
    shell_outlet_cell: int  # segment index of the shell outlet

    @property
    def location_ids(self) -> tuple[str, ...]:
        return tuple(loc.id for loc in self.locations)

    @property
    def n_cells(self) -> int:
        d = self.derived
        return 2 * d.passes * d.segments + d.segments


def _flow_topology(d: ThermalGeometry) -> tuple[Any, Any, int, int]:
    n, p_count = d.segments, d.passes
    up_tube = np.full(p_count * n, -1, dtype=np.int64)
    last_cell = -1  # outlet cell of the previous pass
    for p in range(p_count):
        order = range(n) if p % 2 == 0 else range(n - 1, -1, -1)
        prev = last_cell
        for k in order:
            c = p * n + k
            up_tube[c] = prev
            prev = c
        last_cell = prev
    shell_base = 2 * p_count * n
    up_shell = np.full(n, -1, dtype=np.int64)
    order = range(n) if d.shell_direction > 0 else range(n - 1, -1, -1)
    prev = -1
    for k in order:
        up_shell[k] = prev
        prev = shell_base + k
    return up_tube, up_shell, last_cell, prev - shell_base


def build(geometry: Geometry, wall_grade: Grade, calibration: Calibration) -> ThermalModel:
    d = derive(geometry)
    up_tube, up_shell, tube_out, shell_out = _flow_topology(d)
    locs = []
    for loc in geometry.locations:
        if isinstance(loc.bc, NozzleRef):
            nz = geometry.nozzle_by_id(loc.bc.nozzle)
            locs.append(
                LocationRef(
                    id=loc.id,
                    zone=loc.zone,
                    x_m=nz.position_mm[0] / 1000.0,
                    segment=d.segment_at(nz.position_mm[0] / 1000.0),
                    tube_pass=0,
                    nozzle_side=nz.side,
                    nozzle_role=nz.role,
                    nozzle_diameter_m=nz.inner_diameter_mm / 1000.0,
                )
            )
        else:
            locs.append(
                LocationRef(
                    id=loc.id,
                    zone=loc.zone,
                    x_m=loc.position_mm[0] / 1000.0,
                    segment=loc.bc.segment,
                    tube_pass=loc.bc.tube_pass,
                    nozzle_side=None,
                    nozzle_role=None,
                    nozzle_diameter_m=0.0,
                )
            )
    return ThermalModel(
        geometry=geometry,
        derived=d,
        tube_fluid=Fluid(geometry.fluids.tube),
        shell_fluid=Fluid(geometry.fluids.shell),
        wall_t_k=np.asarray(wall_grade.temperature_c, dtype=np.float64) + KELVIN_OFFSET,
        wall_lambda=np.asarray(wall_grade.lambda_w_mk, dtype=np.float64),
        wall_cp=np.asarray(wall_grade.cp_j_kgk, dtype=np.float64),
        wall_rho=wall_grade.density_kg_m3,
        calibration=calibration,
        locations=tuple(locs),
        up_tube=up_tube,
        up_shell=up_shell,
        tube_outlet_cell=tube_out,
        shell_outlet_cell=shell_out,
    )


# --- coefficients ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Coefficients:
    """Everything frozen over one step. Per tube cell arrays have shape (P*N,)."""

    c_tube: FloatArray  # m cp, W/K
    c_shell: FloatArray  # (N,)
    g_in: FloatArray  # tube fluid -> wall conductance, W/K
    g_out: FloatArray  # (P*N,) shell fluid -> wall conductance, W/K
    cap_tube: FloatArray  # J/K
    cap_wall: FloatArray
    cap_shell: FloatArray  # (N,)
    h_tube: FloatArray  # correlation value, before calibration factors
    h_shell: FloatArray  # (N,)
    tube_dp_pa: float
    shell_dp_pa: float
    tube_sat_k: float | None
    shell_sat_k: float | None


def _inputs_vector(mi: ModelInput) -> FloatArray:
    return np.array(
        [
            max(mi.tube.flow_kg_s, 0.0),
            mi.tube.pressure_pa_abs,
            mi.tube.temperature_k,
            max(mi.shell.flow_kg_s, 0.0),
            mi.shell.pressure_pa_abs,
            mi.shell.temperature_k,
        ],
        dtype=np.float64,
    )


def _cap(fluid: Fluid, p: float, t_in: float) -> float | None:
    """Temperature cap for property evaluation: just below saturation for a liquid side."""
    t_sat = fluid.saturation_k(p)
    if t_sat is None or t_in >= t_sat:
        return None
    return t_sat - SATURATION_CLAMP_K


def _cell_means(model: ThermalModel, state: ThermalState) -> tuple[FloatArray, FloatArray]:
    """Mean of inlet and outlet temperature of every tube cell (P*N,) and shell cell (N,)."""
    z = _pack(state)
    u = (state.inputs[2], state.inputs[5])
    tube = state.tube_k.ravel()
    up_t = np.where(model.up_tube >= 0, z[np.maximum(model.up_tube, 0)], u[0])
    up_s = np.where(model.up_shell >= 0, z[np.maximum(model.up_shell, 0)], u[1])
    return 0.5 * (up_t + tube), 0.5 * (up_s + state.shell_k)


def profiles(model: ThermalModel, state: ThermalState) -> tuple[FloatArray, FloatArray]:
    """Fluid temperatures at the N + 1 cell boundaries x = 0, dx, ..., L: tube (P, N + 1) and
    shell (N + 1,). A cell's outlet sits at its downstream boundary."""
    d = model.derived
    n = d.segments
    z = _pack(state)
    tube = np.empty((d.passes, n + 1))
    for p in range(d.passes):
        first = p * n if p % 2 == 0 else p * n + n - 1
        up = int(model.up_tube[first])
        t_in = float(state.inputs[2]) if up < 0 else float(z[up])
        if p % 2 == 0:
            tube[p, 0] = t_in
            tube[p, 1:] = state.tube_k[p]
        else:
            tube[p, n] = t_in
            tube[p, :n] = state.tube_k[p]
    shell = np.empty(n + 1)
    if d.shell_direction > 0:
        shell[0] = state.inputs[5]
        shell[1:] = state.shell_k
    else:
        shell[n] = state.inputs[5]
        shell[:n] = state.shell_k
    return tube, shell


def coefficients(
    model: ThermalModel, state: ThermalState, inputs: FloatArray, bundle: tuple[float, float]
) -> Coefficients:
    """Fluid properties and heat transfer at the state's temperatures and the given inputs
    (flows and pressures). `bundle` holds the calibration factors (tube, shell) of the bundle."""
    d = model.derived
    bd = d.bell_delaware
    m_t, p_t, t_t_in, m_s, p_s, t_s_in = (float(x) for x in inputs)
    tube_mean, shell_mean = _cell_means(model, state)
    wall = state.wall_k.ravel()
    wall_by_segment = state.wall_k.mean(axis=0)

    cap_t = _cap(model.tube_fluid, p_t, t_t_in)
    cap_s = _cap(model.shell_fluid, p_s, t_s_in)
    rho_t, cp_t, mu_t, k_t = model.tube_fluid.properties(p_t, tube_mean, cap_t)
    _, cp_tw, mu_tw, k_tw = model.tube_fluid.properties(p_t, wall, cap_t)
    rho_s, cp_s, mu_s, k_s = model.shell_fluid.properties(p_s, shell_mean, cap_s)
    _, _, mu_sw, _ = model.shell_fluid.properties(p_s, wall_by_segment, cap_s)

    # tube side: pipe flow through the tubes of one pass (FR-10)
    length_pass = d.length_m
    h_t = corr.pipe_htc(
        m_t, d.tube_inner_diameter_m, mu_t, k_t, cp_t * mu_t / k_t, length_pass, d.tubes_per_pass
    )
    h_t = h_t * corr.liquid_wall_correction_tube(cp_t * mu_t / k_t, cp_tw * mu_tw / k_tw)
    h_t = np.maximum(h_t, H_MIN_W_M2K)
    # shell side: Bell-Delaware (FR-10)
    h_s = corr.bell_delaware_htc(bd, m_s, cp_s, mu_s, k_s, mu_sw)
    h_s = np.maximum(h_s, H_MIN_W_M2K)

    lam = np.interp(wall, model.wall_t_k, model.wall_lambda)
    r_wall = math.log(d.tube_outer_diameter_m / d.tube_inner_diameter_m) / (
        2.0 * math.pi * lam * d.dx_m * d.tubes_per_pass
    )
    g_in = 1.0 / (1.0 / (h_t * bundle[0] * d.cell_inner_area_m2) + 0.5 * r_wall)
    h_s_cells = np.tile(h_s, d.passes)
    g_out = 1.0 / (1.0 / (h_s_cells * bundle[1] * d.cell_outer_area_m2) + 0.5 * r_wall)
    cw = np.interp(wall, model.wall_t_k, model.wall_cp)

    tube_dp = corr.tube_side_pressure_drop(
        m_t,
        float(rho_t.mean()),
        float(mu_t.mean()),
        d.tube_inner_diameter_m,
        length_pass,
        d.tubes_per_pass,
        d.passes,
    )
    shell_dp = corr.bell_delaware_pressure_drop(
        bd, m_s, float(rho_s.mean()), float(mu_s.mean()), float(mu_sw.mean())
    )
    return Coefficients(
        c_tube=m_t * cp_t,
        c_shell=m_s * cp_s,
        g_in=g_in,
        g_out=g_out,
        cap_tube=rho_t * cp_t * d.cell_tube_fluid_volume_m3,
        cap_wall=model.wall_rho * cw * d.cell_wall_volume_m3,
        cap_shell=rho_s * cp_s * d.cell_shell_fluid_volume_m3,
        h_tube=h_t,
        h_shell=h_s,
        tube_dp_pa=tube_dp,
        shell_dp_pa=shell_dp,
        tube_sat_k=model.tube_fluid.saturation_k(p_t),
        shell_sat_k=model.shell_fluid.saturation_k(p_s),
    )


def upwind_weight(ntu: FloatArray) -> FloatArray:
    """w = 1/NTU - 1/(e^NTU - 1): weight of the cell inlet in the mean driving temperature."""
    x = np.asarray(ntu, dtype=np.float64)
    small = x < 1e-3
    large = x > 50.0
    safe = np.where(small | large, 1.0, x)
    mid = 1.0 / safe - 1.0 / np.expm1(safe)
    out: FloatArray = np.where(
        small, 0.5 - x / 12.0, np.where(large, 1.0 / np.maximum(x, 1.0), mid)
    )
    return out


def assemble(model: ThermalModel, c: Coefficients) -> tuple[FloatArray, FloatArray]:
    """A (n, n) and B (n, 2) of dT/dt = A T + B u, u = (tube inlet, shell inlet)."""
    d = model.derived
    pn = d.passes * d.segments
    n = model.n_cells
    a = np.zeros((n, n))
    b = np.zeros((n, 2))

    def add(rows: Any, cols: Any, vals: FloatArray, inlet: int) -> None:
        """Add vals at (rows, cols); a column of -1 means the inlet temperature `inlet`."""
        ext = cols < 0
        np.add.at(a, (rows[~ext], cols[~ext]), vals[~ext])
        np.add.at(b, (rows[ext], np.full(int(ext.sum()), inlet)), vals[ext])

    cells = np.arange(pn)
    walls = pn + cells
    ct = c.c_tube
    gi = c.g_in
    w = upwind_weight(gi / np.maximum(ct, 1e-12))
    up = model.up_tube
    # tube fluid: Ct (T_up - T) - Gi (w T_up + (1 - w) T - T_w)
    add(cells, up, ct - gi * w, 0)
    add(cells, cells, -ct - gi * (1.0 - w), 0)
    add(cells, walls, gi, 0)
    # wall, from the tube fluid: Gi (w T_up + (1 - w) T - T_w)
    add(walls, up, gi * w, 0)
    add(walls, cells, gi * (1.0 - w), 0)
    add(walls, walls, -gi, 0)

    # shell fluid, one segment exchanging with the wall of every pass at the same x
    seg = np.arange(d.segments)
    shell = 2 * pn + seg
    cs = c.c_shell
    go = c.g_out.reshape(d.passes, d.segments)
    ws = upwind_weight(go.sum(axis=0) / np.maximum(cs, 1e-12))
    ups = model.up_shell
    add(shell, ups, cs, 1)
    add(shell, shell, -cs, 1)
    for p in range(d.passes):
        g = go[p]
        wall_p = pn + p * d.segments + seg
        # flux shell -> wall: G (ws T_up + (1 - ws) T_s - T_w)
        add(shell, ups, -g * ws, 1)
        add(shell, shell, -g * (1.0 - ws), 1)
        add(shell, wall_p, g, 1)
        add(wall_p, ups, g * ws, 1)
        add(wall_p, shell, g * (1.0 - ws), 1)
        add(wall_p, wall_p, -g, 1)

    cap = np.concatenate([c.cap_tube, c.cap_wall, c.cap_shell])
    return a / cap[:, None], b / cap[:, None]


def _pack(state: ThermalState) -> FloatArray:
    return np.concatenate([state.tube_k.ravel(), state.wall_k.ravel(), state.shell_k])


def _unpack(model: ThermalModel, z: FloatArray, inputs: FloatArray) -> ThermalState:
    d = model.derived
    pn = d.passes * d.segments
    return ThermalState(
        tube_k=z[:pn].reshape(d.passes, d.segments).copy(),
        wall_k=z[pn : 2 * pn].reshape(d.passes, d.segments).copy(),
        shell_k=z[2 * pn :].copy(),
        inputs=inputs.copy(),
    )


def _bundle_factors(model: ThermalModel) -> tuple[float, float]:
    f = model.calibration.factors
    return f.tube.bundle, f.shell.bundle


def _propagate(
    a: FloatArray, b: FloatArray, z0: FloatArray, u0: FloatArray, u1: FloatArray, tau: float
) -> FloatArray:
    """Exact solution after tau of dz/dt = A z + B u(t), u linear from u0 to u1."""
    n = a.shape[0]
    m = np.zeros((n + 4, n + 4))
    m[:n, :n] = a
    m[:n, n : n + 2] = b
    m[n : n + 2, n + 2 :] = np.eye(2)
    rate = (u1 - u0) / tau
    out: FloatArray = expm(m * tau) @ np.concatenate([z0, u0, rate])
    return out[:n]


# --- public API (spec 5.2) ----------------------------------------------------------------


def steady(model: ThermalModel, mi: ModelInput) -> ThermalState:
    """Steady state for the inputs: solves A T + B u = 0, updating properties a fixed number of
    times."""
    d = model.derived
    g = model.geometry
    inputs = _inputs_vector(mi)
    solve_inputs = inputs.copy()
    solve_inputs[0] = max(inputs[0], STEADY_MIN_FLOW_SHARE * g.design.tube.flow_kg_s)
    solve_inputs[3] = max(inputs[3], STEADY_MIN_FLOW_SHARE * g.design.shell.flow_kg_s)
    t_t, t_s = inputs[2], inputs[5]
    pn = d.passes * d.segments
    state = ThermalState(
        tube_k=np.full((d.passes, d.segments), t_t),
        wall_k=np.full((d.passes, d.segments), 0.5 * (t_t + t_s)),
        shell_k=np.full(d.segments, t_s),
        inputs=inputs,
    )
    u = np.array([t_t, t_s])
    for _ in range(STEADY_ITERATIONS):
        c = coefficients(model, state, solve_inputs, _bundle_factors(model))
        a, b = assemble(model, c)
        z = np.linalg.solve(a, -b @ u)
        state = _unpack(model, z, inputs)
    assert state.tube_k.size == pn
    return state


def initial_state(model: ThermalModel, mi: ModelInput) -> ThermalState:
    return steady(model, mi)


def advance(
    model: ThermalModel, th_state: ThermalState, mi: ModelInput, dt_s: float
) -> tuple[ThermalState, Coefficients]:
    """Advance by dt_s. The inlet temperatures ramp linearly from the previous to the new
    inputs (FR-8 interpolation); during mi.hold_s at the start they are held (long gap)."""
    new_inputs = _inputs_vector(mi)
    old = th_state.inputs
    z = _pack(th_state)
    bundle = _bundle_factors(model)
    hold = min(max(mi.hold_s, 0.0), dt_s)
    state = th_state
    if hold > 0.0:
        c = coefficients(model, state, old, bundle)
        a, b = assemble(model, c)
        u_old = np.array([old[2], old[5]])
        z = _propagate(a, b, z, u_old, u_old, hold)
        state = _unpack(model, z, old)
    ramp = dt_s - hold
    if ramp > 0.0:
        mid = 0.5 * (state.inputs + new_inputs)
        c = coefficients(model, state, mid, bundle)
        a, b = assemble(model, c)
        u0 = np.array([state.inputs[2], state.inputs[5]])
        u1 = np.array([new_inputs[2], new_inputs[5]])
        z = _propagate(a, b, z, u0, u1, ramp)
    new_state = _unpack(model, z, new_inputs)
    # boundary conditions are reported with coefficients at the end-of-step temperatures
    return new_state, coefficients(model, new_state, new_inputs, bundle)


def location_bcs(
    model: ThermalModel, state: ThermalState, mi: ModelInput, c: Coefficients | None = None
) -> list[LocationBC]:
    """Fluid temperature and heat transfer coefficient on each side at each location (FR-12).
    The temperatures are interpolated along the fluid profile at the location's x position;
    the heat transfer coefficients are those of the referenced segment (or the nozzle)."""
    if c is None:
        c = coefficients(model, state, state.inputs, _bundle_factors(model))
    d = model.derived
    tube_profile, shell_profile = profiles(model, state)
    xs = np.linspace(0.0, d.length_m, d.segments + 1)
    f = model.calibration.factors
    range_flag = _calibrated_range_flag(model, mi)
    out = []
    for loc in model.locations:
        cell = loc.tube_pass * d.segments + loc.segment
        x = min(max(loc.x_m, 0.0), d.length_m)
        t_tube = float(np.interp(x, xs, tube_profile[loc.tube_pass]))
        h_tube = float(c.h_tube[cell]) * getattr(f.tube, loc.zone)
        t_shell = float(np.interp(x, xs, shell_profile))
        h_shell = float(c.h_shell[loc.segment]) * getattr(f.shell, loc.zone)
        if loc.nozzle_side is not None:
            t_noz, h_noz = _nozzle(model, state, loc)
            if loc.nozzle_side == "tube":
                t_tube, h_tube = t_noz, h_noz * f.tube.nozzle
                h_shell = float(c.h_shell[loc.segment]) * f.shell.bundle
            else:
                t_shell, h_shell = t_noz, h_noz * f.shell.nozzle
                h_tube = float(c.h_tube[cell]) * f.tube.bundle
        flags = range_flag
        if (c.tube_sat_k is not None and t_tube > c.tube_sat_k - PHASE_CHANGE_MARGIN_K) or (
            c.shell_sat_k is not None and t_shell > c.shell_sat_k - PHASE_CHANGE_MARGIN_K
        ):
            flags |= Flag.PHASE_CHANGE_RISK
        out.append(
            LocationBC(
                location=loc.id,
                tube_temperature_k=t_tube,
                tube_htc_w_m2k=h_tube,
                shell_temperature_k=t_shell,
                shell_htc_w_m2k=h_shell,
                tube_pressure_pa_gauge=mi.tube.pressure_pa_abs - ATMOSPHERE_PA,
                shell_pressure_pa_gauge=mi.shell.pressure_pa_abs - ATMOSPHERE_PA,
                tube_pressure_drop_pa=c.tube_dp_pa,
                shell_pressure_drop_pa=c.shell_dp_pa,
                flags=int(flags),
            )
        )
    return out


def step(
    model: ThermalModel, th_state: ThermalState, mi: ModelInput, dt_s: float
) -> tuple[ThermalState, list[LocationBC]]:
    """spec 5.2: thermal.step(th_state, model_input, dt) -> (th_state, LocationBC[])."""
    new_state, c = advance(model, th_state, mi, dt_s)
    return new_state, location_bcs(model, new_state, mi, c)


def outlet_temperatures(model: ThermalModel, state: ThermalState) -> tuple[float, float]:
    return float(state.tube_k.ravel()[model.tube_outlet_cell]), float(
        state.shell_k[model.shell_outlet_cell]
    )


def _nozzle(model: ThermalModel, state: ThermalState, loc: LocationRef) -> tuple[float, float]:
    """Fluid temperature and pipe-flow heat transfer coefficient in a nozzle (FR-10)."""
    tube_out, shell_out = outlet_temperatures(model, state)
    if loc.nozzle_side == "tube":
        fluid, m, p = model.tube_fluid, state.inputs[0], state.inputs[1]
        t = state.inputs[2] if loc.nozzle_role == "inlet" else tube_out
        t_in = state.inputs[2]
    else:
        fluid, m, p = model.shell_fluid, state.inputs[3], state.inputs[4]
        t = state.inputs[5] if loc.nozzle_role == "inlet" else shell_out
        t_in = state.inputs[5]
    _, cp, mu, k = fluid.properties(float(p), np.array([t]), _cap(fluid, float(p), float(t_in)))
    dn = loc.nozzle_diameter_m
    h = corr.pipe_htc(float(m), dn, mu, k, cp * mu / k, NOZZLE_LENGTH_DIAMETERS * dn)
    return float(t), max(float(h[0]), H_MIN_W_M2K)


def _calibrated_range_flag(model: ThermalModel, mi: ModelInput) -> int:
    cal = model.calibration
    if cal.version == 0 or cal.valid_range is None:
        return 0
    for side, meas in (("tube", mi.tube), ("shell", mi.shell)):
        r = getattr(cal.valid_range, side)
        p_lo, p_hi = (bar_g_to_pa_abs(x) for x in r.pressure_bar_g)
        t_lo, t_hi = (c_to_k(x) for x in r.temperature_c)
        if not (
            r.flow_kg_s[0] <= meas.flow_kg_s <= r.flow_kg_s[1]
            and p_lo <= meas.pressure_pa_abs <= p_hi
            and t_lo <= meas.temperature_k <= t_hi
        ):
            return int(Flag.OUT_OF_CALIBRATED_RANGE)
    return 0


def design_input(geometry: Geometry, tube_flow: float, shell_flow: float) -> ModelInput:
    """Design temperatures and pressures with the given flows."""
    dt, ds = geometry.design.tube, geometry.design.shell
    return ModelInput(
        ts_us=0,
        tube=SideMeasurement(
            tube_flow, bar_g_to_pa_abs(dt.pressure_bar_g), c_to_k(dt.temperature_c)
        ),
        shell=SideMeasurement(
            shell_flow, bar_g_to_pa_abs(ds.pressure_bar_g), c_to_k(ds.temperature_c)
        ),
    )


def htc_at_flow_levels(model: ThermalModel) -> tuple[FloatArray, FloatArray]:
    """Heat transfer coefficient at each location for each precompute flow level: tube side
    (L, Ft) with the shell at design flow, shell side (L, Fs) with the tube at design flow.
    Steady state at the design temperatures and pressures, without calibration factors (the
    library must not depend on calibration.yaml). Used by the precompute."""
    model = replace(model, calibration=UNCALIBRATED)
    g = model.geometry
    levels_t = g.flow_levels.tube_kg_s
    levels_s = g.flow_levels.shell_kg_s
    n_loc = len(model.locations)
    h_t = np.zeros((n_loc, len(levels_t)))
    h_s = np.zeros((n_loc, len(levels_s)))
    for i, m in enumerate(levels_t):
        mi = design_input(g, m, g.design.shell.flow_kg_s)
        bcs = location_bcs(model, steady(model, mi), mi)
        h_t[:, i] = [bc.tube_htc_w_m2k for bc in bcs]
    for i, m in enumerate(levels_s):
        mi = design_input(g, g.design.tube.flow_kg_s, m)
        bcs = location_bcs(model, steady(model, mi), mi)
        h_s[:, i] = [bc.shell_htc_w_m2k for bc in bcs]
    return h_t, h_s
