"""Correlations (FR-10, FR-12) against hand calculations from the published formulas, limits and
continuity.

Reference values are worked by hand in the docstrings, step by step from the equations cited in
twin/thermal/correlations.py, so a wrong constant in the code shows up as a mismatch.

Not yet done: a check of Bell-Delaware against a worked textbook example (plan, phase 2). The
coefficient table was copied from Taborek (HEDH) and is listed for checking in docs/STATUS.md.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from tests.helpers import EXCHANGER_DIR
from twin.config import load_config
from twin.thermal import correlations as c
from twin.thermal.geometry import bell_delaware_geometry


def test_petukhov_friction_hand_calc() -> None:
    """Re = 1e5: 0.790 ln(1e5) - 1.64 = 9.09519 - 1.64 = 7.45519; f = 7.45519^-2 = 0.017992."""
    assert math.isclose(float(c.petukhov_friction(1e5)), 0.017992, rel_tol=1e-4)


def test_gnielinski_hand_calc() -> None:
    """Re = 1e5, Pr = 5: f/8 = 0.0022490; numerator 0.0022490 x 99000 x 5 = 1113.26;
    denominator 1 + 12.7 x sqrt(0.0022490) x (5^(2/3) - 1) = 1 + 0.60228 x 1.92402 = 2.15880;
    Nu = 515.68."""
    assert math.isclose(float(c.gnielinski_nu(1e5, 5.0)), 515.68, rel_tol=1e-3)


def test_gnielinski_close_to_dittus_boelter() -> None:
    """Independent correlation: Dittus-Boelter (heating) 0.023 Re^0.8 Pr^0.4 agrees with
    Gnielinski within about 20 % for 1e4 < Re < 1e5 (it falls further below at higher Re and
    Pr, a known weakness of Dittus-Boelter)."""
    for re in (2e4, 5e4, 1e5):
        for pr in (0.7, 2.0, 5.0):
            db = 0.023 * re**0.8 * pr**0.4
            assert abs(float(c.gnielinski_nu(re, pr)) / db - 1.0) < 0.2, (re, pr)


def test_hausen_hand_calc_and_limit() -> None:
    """Re = 1000, Pr = 5, d/L = 0.01: Gz = 50; 0.0668 x 50 = 3.34; 50^(2/3) = 13.572;
    3.34 / (1 + 0.04 x 13.572) = 2.1648; Nu = 3.66 + 2.1648 = 5.8248. Long tube: 3.66."""
    assert math.isclose(float(c.hausen_nu(1000.0, 5.0, 0.01)), 5.8248, rel_tol=1e-4)
    assert math.isclose(float(c.hausen_nu(100.0, 1.0, 1e-9)), 3.66, rel_tol=1e-6)


@pytest.mark.parametrize("edge", [c.RE_LAMINAR, c.RE_TURBULENT])
def test_tube_blend_continuous_at_edges(edge: float) -> None:
    for pr in (0.7, 3.0, 50.0):
        below = float(c.tube_nu(edge * (1 - 1e-9), pr, 0.005))
        above = float(c.tube_nu(edge * (1 + 1e-9), pr, 0.005))
        assert math.isclose(below, above, rel_tol=1e-6)
        fb = float(c.tube_friction(edge * (1 - 1e-9)))
        fa = float(c.tube_friction(edge * (1 + 1e-9)))
        assert math.isclose(fb, fa, rel_tol=1e-6)


def test_tube_blend_monotonic_in_transition() -> None:
    re = np.linspace(c.RE_LAMINAR, c.RE_TURBULENT, 200)
    nu = c.tube_nu(re, 3.0, 0.005)
    assert np.all(np.diff(nu) > 0)


def test_laminar_friction() -> None:
    assert math.isclose(float(c.tube_friction(1000.0)), 0.064, rel_tol=1e-12)


def test_pipe_htc_units() -> None:
    """Water-like fluid: 1 kg/s through one 50 mm pipe, mu 1e-3, k 0.6, Pr 7.
    Re = 4 m / (pi d mu) = 25465; h = Nu k / d."""
    h = float(c.pipe_htc(1.0, 0.05, 1e-3, 0.6, 7.0, 5.0))
    re = 4.0 / (math.pi * 0.05 * 1e-3)
    assert math.isclose(float(c.pipe_reynolds(1.0, 0.05, 1e-3)), re, rel_tol=1e-12)
    assert math.isclose(h, float(c.gnielinski_nu(re, 7.0)) * 0.6 / 0.05, rel_tol=1e-12)


def test_tube_pressure_drop_hand_calc() -> None:
    """100 tubes of 20 mm, 2 passes of 5 m, 10 kg/s, rho 1000, mu 1e-3:
    area 100 x pi/4 x 0.02^2 = 0.0314159 m2, v = 0.318310 m/s, Re = 6366.2 (transition);
    g = (6366.2 - 2300) / 7700 = 0.52808; f_P(1e4) = (0.790 x 9.21034 - 1.64)^-2 = 0.031480;
    f = 0.47192 x 64/2300 + 0.52808 x 0.031480 = 0.013132 + 0.016624 = 0.029756;
    dp = (0.029756 x 2 x 5/0.02 + 8) x 50.661 = (14.878 + 8) x 50.661 = 1159.0 Pa."""
    dp = c.tube_side_pressure_drop(10.0, 1000.0, 1e-3, 0.02, 5.0, 100, 2)
    assert math.isclose(dp, 1159.0, rel_tol=1e-3)


# --- Bell-Delaware ------------------------------------------------------------------------


def example_bd():  # type: ignore[no-untyped-def]
    return bell_delaware_geometry(load_config(EXCHANGER_DIR).geometry)


def test_bell_delaware_geometry_hand_calc() -> None:
    """Example exchanger: Ds 0.6, do 0.01905, Ltp 0.0254 (30 deg), Lbb 0.013, Lbc 0.3, Bc 0.25.
    Dotl = 0.587, Dctl = 0.56795; Sm = 0.3 x (0.013 + 0.56795/0.0254 x 0.00635) = 0.046496 m2.
    theta_ctl = 2 acos(0.6 x 0.5 / 0.56795) = 2 acos(0.528216) = 2.02854 rad;
    Fw = (2.02854 - sin 2.02854) / (2 pi) = (2.02854 - 0.89802) / 6.28319 = 0.17993;
    Fc = 1 - 2 Fw = 0.64015. Ntcc = 0.6 / (0.866 x 0.0254) x 0.5 = 13.638."""
    g = example_bd()
    assert math.isclose(g.sm, 0.046496, rel_tol=1e-4)
    assert math.isclose(g.fw, 0.17993, rel_tol=2e-3)
    assert math.isclose(g.fc, 0.64015, rel_tol=1e-3)
    assert math.isclose(g.ntcc, 13.638, rel_tol=1e-3)


def test_ideal_bank_hand_calc() -> None:
    """30 deg, Re 2e4, Ltp/do = 1.33333: a = 1.450 / (1 + 0.14 x 2e4^0.519) = 1.450 / 24.898
    = 0.058237; j = 0.321 x (1.33/1.33333)^a x 2e4^-0.388 = 0.321 x 0.99985 x 0.021436
    = 0.0068800."""
    j, _ = c.ideal_bank_j_f(2e4, 30, 25.4 / 19.05)
    assert math.isclose(float(j), 0.0068800, rel_tol=2e-3)


def test_bell_delaware_factors_in_published_ranges() -> None:
    """Taborek: J_c 0.53-1.15, J_l 0.2-1 (typ. 0.7-0.8), J_b 0.7-1, J_s 0.85-1, J_r >= 0.4;
    the product is typically 0.6 for a well designed exchanger, rarely below 0.4."""
    g = example_bd()
    for re in (50.0, 500.0, 5e3, 5e4):
        f = c.bell_delaware_factors(g, re)
        assert 0.53 <= f.jc <= 1.15
        assert 0.2 <= f.jl <= 1.0
        assert 0.7 <= float(f.jb) <= 1.0
        assert 0.85 <= float(f.js) <= 1.0
        assert 0.4 <= float(f.jr) <= 1.0
        product = f.jc * f.jl * float(f.jb * f.js * f.jr)
        assert 0.4 <= product <= 1.0


def test_jr_laminar_interpolation() -> None:
    g = example_bd()
    nc = (g.ntcc + g.ntcw) * (g.nb + 1)
    jr_star = (10.0 / nc) ** 0.18
    assert math.isclose(float(c.bell_delaware_factors(g, 10.0).jr), max(jr_star, 0.4))
    assert float(c.bell_delaware_factors(g, 100.0).jr) == 1.0
    mid = float(c.bell_delaware_factors(g, 60.0).jr)
    assert math.isclose(mid, max(jr_star + (20 - 60) / 80 * (jr_star - 1), 0.4))


def test_shell_htc_and_dp_scale_with_flow() -> None:
    """Turbulent cross flow: h ~ m^0.6-0.7 and dp ~ m^1.7-2 (Re exponents of j and f)."""
    g = example_bd()
    props = dict(cp=4200.0, mu=3e-4, k=0.67, mu_wall=2.5e-4)
    h1 = float(c.bell_delaware_htc(g, 15.0, **props))
    h2 = float(c.bell_delaware_htc(g, 30.0, **props))
    assert 0.55 < math.log(h2 / h1) / math.log(2.0) < 0.75
    dp1 = c.bell_delaware_pressure_drop(g, 15.0, 960.0, 3e-4, 2.5e-4)
    dp2 = c.bell_delaware_pressure_drop(g, 30.0, 960.0, 3e-4, 2.5e-4)
    assert 1.6 < math.log(dp2 / dp1) / math.log(2.0) < 2.0
    assert c.bell_delaware_pressure_drop(g, 0.0, 960.0, 3e-4, 2.5e-4) == 0.0
