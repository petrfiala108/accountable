"""The only place that converts between SI (inside the calculation) and engineering units
(database and API). Spec 7.2; open question 8 (gauge pressure, 1.01325 bar atmosphere)."""

from __future__ import annotations

ATMOSPHERE_PA = 101_325.0
KELVIN_OFFSET = 273.15


def bar_g_to_pa_abs(p_bar_g: float) -> float:
    return p_bar_g * 1e5 + ATMOSPHERE_PA


def pa_abs_to_bar_g(p_pa: float) -> float:
    return (p_pa - ATMOSPHERE_PA) / 1e5


def bar_g_to_pa_gauge(p_bar_g: float) -> float:
    return p_bar_g * 1e5


def c_to_k(t_c: float) -> float:
    return t_c + KELVIN_OFFSET


def k_to_c(t_k: float) -> float:
    return t_k - KELVIN_OFFSET


def pa_to_mpa(s_pa: float) -> float:
    return s_pa / 1e6


def mpa_to_pa(s_mpa: float) -> float:
    return s_mpa * 1e6
