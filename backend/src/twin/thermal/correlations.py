"""Heat transfer and pressure drop correlations (FR-10, FR-12). Pure functions, SI units.
Every function accepts NumPy arrays (one value per cell) and returns arrays of the same shape.

Sources
-------
* [G76]  V. Gnielinski, "New equations for heat and mass transfer in turbulent pipe and channel
         flow", Int. Chem. Eng. 16 (1976) 359-368. Friction factor of Petukhov (1970).
* [VDI]  VDI Heat Atlas, 2nd ed. (2010), G1 sections 3.1-3.3 and 4.1 (laminar, Hausen form for
         a developing temperature profile, and the transition blend between Re 2300 and 10^4).
* [TAB]  J. Taborek, "Shell-and-tube heat exchangers: single-phase flow", Heat Exchanger Design
         Handbook, section 3.3 (1983); coefficients also in Thulukkanam, *Heat Exchanger Design
         Handbook*, 2nd ed. (2013), table 4.3, and Serth, *Process Heat Transfer* (2007),
         table 6.1 (Bell-Delaware).
* [KERN] D. Q. Kern, *Process Heat Transfer* (1950): return losses, 4 velocity heads per pass.

The Bell-Delaware coefficient table is data copied from [TAB]. It has not been checked against
a worked textbook example in this repository yet (docs/STATUS.md).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from twin.model_types import FloatArray
from twin.thermal.geometry import BellDelawareGeometry

RE_LAMINAR = 2300.0  # [VDI] G1 eq. 26: laminar up to here
RE_TURBULENT = 1.0e4  # [VDI] G1 eq. 26: fully turbulent from here
NU_LAMINAR_WALL_T = 3.66  # fully developed, constant wall temperature [VDI] G1 eq. 4


def _arr(x: FloatArray | float) -> FloatArray:
    return np.asarray(x, dtype=np.float64)


# --- tube side ----------------------------------------------------------------------------


def petukhov_friction(re: FloatArray | float) -> FloatArray:
    """Darcy friction factor of a smooth tube (Petukhov), f = (0.790 ln Re - 1.64)^-2, as
    used in [G76]. Meant for Re >= 2300."""
    r = np.maximum(_arr(re), 1.0)
    out: FloatArray = (0.790 * np.log(r) - 1.64) ** -2
    return out


def gnielinski_nu(re: FloatArray | float, pr: FloatArray | float) -> FloatArray:
    """Turbulent Nusselt number [G76] eq. (11), valid 2300 < Re < 5e6, 0.5 < Pr < 2000."""
    r = _arr(re)
    p = _arr(pr)
    f = petukhov_friction(r)
    out: FloatArray = (
        (f / 8.0) * (r - 1000.0) * p / (1.0 + 12.7 * np.sqrt(f / 8.0) * (p ** (2.0 / 3.0) - 1.0))
    )
    return out


def hausen_nu(re: FloatArray | float, pr: FloatArray | float, d_over_l: float) -> FloatArray:
    """Laminar Nusselt number, constant wall temperature, thermally developing flow
    (Hausen): Nu = 3.66 + 0.0668 Gz / (1 + 0.04 Gz^(2/3)), Gz = Re Pr d / L."""
    gz = _arr(re) * _arr(pr) * d_over_l
    out: FloatArray = NU_LAMINAR_WALL_T + 0.0668 * gz / (1.0 + 0.04 * gz ** (2.0 / 3.0))
    return out


def tube_nu(re: FloatArray | float, pr: FloatArray | float, d_over_l: float) -> FloatArray:
    """Nusselt number over the whole Re range: laminar (Hausen) up to 2300, Gnielinski from
    10^4, and in between the linear blend of [VDI] G1 eq. (26):
    Nu = (1 - g) Nu_lam(2300) + g Nu_turb(10^4), g = (Re - 2300) / (10^4 - 2300)."""
    r = _arr(re)
    p = _arr(pr)
    lam = hausen_nu(r, p, d_over_l)
    turb = gnielinski_nu(np.maximum(r, RE_TURBULENT), p)
    gamma = np.clip((r - RE_LAMINAR) / (RE_TURBULENT - RE_LAMINAR), 0.0, 1.0)
    blend = (1.0 - gamma) * hausen_nu(RE_LAMINAR, p, d_over_l) + gamma * gnielinski_nu(
        RE_TURBULENT, p
    )
    out: FloatArray = np.where(r <= RE_LAMINAR, lam, np.where(r >= RE_TURBULENT, turb, blend))
    return out


def tube_friction(re: FloatArray | float) -> FloatArray:
    """Darcy friction factor over the whole Re range: 64/Re laminar, Petukhov turbulent,
    linear blend between Re 2300 and 10^4 (same blend as tube_nu)."""
    r = np.maximum(_arr(re), 1e-9)
    gamma = np.clip((r - RE_LAMINAR) / (RE_TURBULENT - RE_LAMINAR), 0.0, 1.0)
    blend = (1.0 - gamma) * 64.0 / RE_LAMINAR + gamma * petukhov_friction(RE_TURBULENT)
    out: FloatArray = np.where(
        r <= RE_LAMINAR,
        64.0 / r,
        np.where(r >= RE_TURBULENT, petukhov_friction(np.maximum(r, RE_TURBULENT)), blend),
    )
    return out


def liquid_wall_correction_tube(pr: FloatArray | float, pr_wall: FloatArray | float) -> FloatArray:
    """(Pr / Pr_wall)^0.11 for liquids [VDI] G1 eq. (30)."""
    out: FloatArray = (_arr(pr) / _arr(pr_wall)) ** 0.11
    return out


def pipe_htc(
    m_dot_kg_s: FloatArray | float,
    diameter_m: float,
    mu: FloatArray | float,
    k: FloatArray | float,
    pr: FloatArray | float,
    length_m: float,
    pipes: int = 1,
) -> FloatArray:
    """Heat transfer coefficient (W/m2K) for flow through `pipes` parallel pipes of inner
    diameter d and length L, using tube_nu. Used for the tube bundle and the nozzles."""
    area = pipes * np.pi / 4.0 * diameter_m**2
    re = np.abs(_arr(m_dot_kg_s)) * diameter_m / (area * _arr(mu))
    out: FloatArray = tube_nu(re, pr, diameter_m / length_m) * _arr(k) / diameter_m
    return out


def pipe_reynolds(
    m_dot_kg_s: FloatArray | float, diameter_m: float, mu: FloatArray | float, pipes: int = 1
) -> FloatArray:
    area = pipes * np.pi / 4.0 * diameter_m**2
    out: FloatArray = np.abs(_arr(m_dot_kg_s)) * diameter_m / (area * _arr(mu))
    return out


def tube_side_pressure_drop(
    m_dot_kg_s: float,
    rho: float,
    mu: float,
    diameter_m: float,
    length_per_pass_m: float,
    tubes_per_pass: int,
    passes: int,
) -> float:
    """Tube-side pressure drop (Pa): friction over all passes plus 4 velocity heads per pass
    for entry, exit and the return [KERN]. Nozzle losses are not included."""
    area = tubes_per_pass * np.pi / 4.0 * diameter_m**2
    v = abs(m_dot_kg_s) / (rho * area)
    re = rho * v * diameter_m / mu
    f = float(tube_friction(re))
    return (f * passes * length_per_pass_m / diameter_m + 4.0 * passes) * rho * v**2 / 2.0


# --- shell side: Bell-Delaware [TAB] ------------------------------------------------------

# Ideal tube bank coefficients per layout: rows for Re >= 1e4, 1e3-1e4, 1e2-1e3, 10-1e2, < 10.
# Each row: (a1, a2, b1, b2). Per layout: (a3, a4, b3, b4). [TAB]; Thulukkanam table 4.3.
_BD_ROWS: dict[int, tuple[tuple[float, float, float, float], ...]] = {
    30: (
        (0.321, -0.388, 0.372, -0.123),
        (0.321, -0.388, 0.486, -0.152),
        (0.593, -0.477, 4.570, -0.476),
        (1.360, -0.657, 45.10, -0.973),
        (1.400, -0.667, 48.00, -1.000),
    ),
    45: (
        (0.370, -0.396, 0.303, -0.126),
        (0.370, -0.396, 0.333, -0.136),
        (0.730, -0.500, 3.500, -0.476),
        (0.498, -0.656, 26.20, -0.913),
        (1.550, -0.667, 32.00, -1.000),
    ),
    90: (
        (0.370, -0.395, 0.391, -0.148),
        (0.107, -0.266, 0.0815, 0.022),
        (0.408, -0.460, 6.0900, -0.602),
        (0.900, -0.631, 32.10, -0.963),
        (0.970, -0.667, 35.00, -1.000),
    ),
}
_BD_EXPONENTS: dict[int, tuple[float, float, float, float]] = {
    30: (1.450, 0.519, 7.00, 0.500),
    45: (1.930, 0.500, 6.59, 0.520),
    90: (1.187, 0.370, 6.30, 0.378),
}
RE_SHELL_LAMINAR = 100.0  # below: laminar constants in J_b, J_s, R_b, R_s and window dp


def _band(re: FloatArray) -> FloatArray:
    """Row index into _BD_ROWS: 0 for Re >= 1e4 ... 4 for Re < 10."""
    out: FloatArray = np.select(
        [re >= 1e4, re >= 1e3, re >= 1e2, re >= 10.0], [0.0, 1.0, 2.0, 3.0], default=4.0
    )
    return out


def ideal_bank_j_f(
    re: FloatArray | float, layout_deg: int, pitch_ratio: float
) -> tuple[FloatArray, FloatArray]:
    """Colburn j and friction factor f of an ideal tube bank [TAB]:
    j = a1 (1.33 / (Ltp/do))^a Re^a2, a = a3 / (1 + 0.14 Re^a4); f likewise with b."""
    r = np.maximum(_arr(re), 1e-9)
    rows = np.array(_BD_ROWS[layout_deg])[_band(r).astype(np.int64)]
    a3, a4, b3, b4 = _BD_EXPONENTS[layout_deg]
    a = a3 / (1.0 + 0.14 * r**a4)
    b = b3 / (1.0 + 0.14 * r**b4)
    j: FloatArray = rows[..., 0] * (1.33 / pitch_ratio) ** a * r ** rows[..., 1]
    f: FloatArray = rows[..., 2] * (1.33 / pitch_ratio) ** b * r ** rows[..., 3]
    return j, f


@dataclass(frozen=True)
class BellDelawareFactors:
    jc: float  # baffle cut and spacing
    jl: float  # baffle leakage
    jb: FloatArray  # bundle bypass (depends on Re through C_bh)
    js: FloatArray  # unequal end spacing
    jr: FloatArray  # laminar adverse temperature gradient


def shell_reynolds(
    g: BellDelawareGeometry, m_dot_kg_s: float, mu: FloatArray | float
) -> FloatArray:
    out: FloatArray = g.do * abs(m_dot_kg_s) / (_arr(mu) * g.sm)
    return out


def bell_delaware_factors(g: BellDelawareGeometry, re: FloatArray | float) -> BellDelawareFactors:
    r = _arr(re)
    laminar = r < RE_SHELL_LAMINAR
    jc = 0.55 + 0.72 * g.fc
    jl = 0.44 * (1.0 - g.rs) + (1.0 - 0.44 * (1.0 - g.rs)) * np.exp(-2.2 * g.rlm)
    c_bh = np.where(laminar, 1.25, 1.35)
    if g.rss < 0.5:
        jb = np.exp(-c_bh * g.fsbp * (1.0 - (2.0 * g.rss) ** (1.0 / 3.0)))
    else:
        jb = np.ones_like(r)
    n = np.where(laminar, 1.0 / 3.0, 0.6)
    li = g.lbi / g.lbc
    lo = g.lbo / g.lbc
    js = (g.nb - 1 + li ** (1.0 - n) + lo ** (1.0 - n)) / (g.nb - 1 + li + lo)
    nc = (g.ntcc + g.ntcw) * (g.nb + 1)
    jr_star = (10.0 / nc) ** 0.18
    jr = np.where(
        r <= 20.0,
        jr_star,
        np.where(r >= RE_SHELL_LAMINAR, 1.0, jr_star + (20.0 - r) / 80.0 * (jr_star - 1.0)),
    )
    return BellDelawareFactors(jc=float(jc), jl=float(jl), jb=jb, js=js, jr=np.maximum(jr, 0.4))


def bell_delaware_htc(
    g: BellDelawareGeometry,
    m_dot_kg_s: float,
    cp: FloatArray | float,
    mu: FloatArray | float,
    k: FloatArray | float,
    mu_wall: FloatArray | float,
) -> FloatArray:
    """Shell-side heat transfer coefficient (W/m2K) [TAB]:
    h = j_i cp (m/Sm) Pr^(-2/3) (mu/mu_w)^0.14 J_c J_l J_b J_s J_r."""
    mu_a = _arr(mu)
    pr = _arr(cp) * mu_a / _arr(k)
    re = shell_reynolds(g, m_dot_kg_s, mu_a)
    j, _ = ideal_bank_j_f(re, g.layout_deg, g.ltp / g.do)
    fac = bell_delaware_factors(g, re)
    h_ideal = (
        j
        * _arr(cp)
        * (abs(m_dot_kg_s) / g.sm)
        * pr ** (-2.0 / 3.0)
        * (mu_a / _arr(mu_wall)) ** 0.14
    )
    out: FloatArray = h_ideal * fac.jc * fac.jl * fac.jb * fac.js * fac.jr
    return out


def bell_delaware_pressure_drop(
    g: BellDelawareGeometry, m_dot_kg_s: float, rho: float, mu: float, mu_wall: float
) -> float:
    """Shell-side pressure drop (Pa) without nozzles [TAB]:
    dp = [(Nb - 1) dp_bi R_b + Nb dp_wi] R_l + 2 dp_bi (1 + Ntcw/Ntcc) R_b R_s."""
    m = abs(m_dot_kg_s)
    if m == 0.0:
        return 0.0
    re = float(shell_reynolds(g, m, mu))
    laminar = re < RE_SHELL_LAMINAR
    _, f = ideal_bank_j_f(re, g.layout_deg, g.ltp / g.do)
    phi = (mu / mu_wall) ** 0.14
    dp_bi = 2.0 * float(f) * g.ntcc * (m / g.sm) ** 2 / (rho * phi)
    if laminar:
        dp_wi = 26.0 * mu * m / (rho * np.sqrt(g.sm * g.sw)) * (
            g.ntcw / (g.ltp - g.do) + g.lbc / g.dw**2
        ) + m**2 / (rho * g.sm * g.sw)
    else:
        dp_wi = (2.0 + 0.6 * g.ntcw) * m**2 / (2.0 * rho * g.sm * g.sw)
    c_bp = 4.5 if laminar else 3.7
    rb = (
        float(np.exp(-c_bp * g.fsbp * (1.0 - (2.0 * g.rss) ** (1.0 / 3.0)))) if g.rss < 0.5 else 1.0
    )
    p = -0.15 * (1.0 + g.rs) + 0.8
    rl = float(np.exp(-1.33 * (1.0 + g.rs) * g.rlm**p))
    n_s = 1.0 if laminar else 0.2
    rs = 0.5 * ((g.lbc / g.lbo) ** (2.0 - n_s) + (g.lbc / g.lbi) ** (2.0 - n_s))
    dp_c = ((g.nb - 1) * dp_bi * rb + g.nb * dp_wi) * rl
    dp_e = 2.0 * dp_bi * (1.0 + g.ntcw / g.ntcc) * rb * rs
    return float(dp_c + dp_e)
