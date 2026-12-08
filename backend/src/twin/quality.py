"""Data quality checks (FR-6..8, C7).

Per inlet signal:

* RANGE   outside the physical range in sensors.yaml
* JUMP    change from the last accepted value faster than max_rate_per_s (the rate is measured
          over the time since that value, so a real step is accepted once enough time passed)
* FROZEN  the raw value has not changed for longer than frozen_s

Per measurement:

* GAP_FILLED   interval longer than the nominal sample interval, up to gap_limit_s: the 1D
               model interpolates linearly (FR-8); the step is still assessed
* GAP          interval longer than gap_limit_s: the previous inputs are held over the gap, the
               results are flagged and the interval counts as time not assessed
* ENERGY_BALANCE  tube and shell duties differ by more than the tolerance (only when both
               outlet temperatures are given); information, not blocking

A signal with RANGE, JUMP or FROZEN is replaced by its last accepted value; the measurement is
blocking (FR-7): its stresses are computed and flagged FROM_FLAGGED_INPUT, it adds no damage,
and its interval is added to time not assessed.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntFlag
from typing import Any

import CoolProp.CoolProp as CP
import numpy as np
import numpy.typing as npt
from CoolProp.CoolProp import AbstractState

from twin.config import Fluids, SensorLimits, Sensors
from twin.model_types import SIGNALS, FloatArray, Measurement, ModelInput, SideMeasurement
from twin.units import ATMOSPHERE_PA, KELVIN_OFFSET

IntArray = npt.NDArray[np.int64]
NO_TIME = -1  # "never" in the timestamp arrays


class SignalFlag(IntFlag):
    """Kinds of per-signal flag. Stored at bit 3 * signal_index + kind (see signal_bit)."""

    RANGE = 1
    JUMP = 2
    FROZEN = 4


SIGNAL_BITS = 3
GAP = 1 << 18
GAP_FILLED = 1 << 19
ENERGY_BALANCE = 1 << 20
BLOCKING_MASK = (1 << (SIGNAL_BITS * len(SIGNALS))) - 1  # every per-signal flag blocks


def signal_bit(signal_index: int, kind: SignalFlag) -> int:
    return int(kind) << (SIGNAL_BITS * signal_index)


def describe(flags: int) -> list[str]:
    """Readable names of the measurement flags, e.g. 'tube_temperature: FROZEN'."""
    out = []
    for i, name in enumerate(SIGNALS):
        for kind in SignalFlag:
            if flags & signal_bit(i, kind):
                out.append(f"{name}: {kind.name}")
    for bit, name in ((GAP, "GAP"), (GAP_FILLED, "GAP_FILLED"), (ENERGY_BALANCE, "ENERGY_BALANCE")):
        if flags & bit:
            out.append(name)
    return out


@dataclass(frozen=True)
class QualityState:
    last_ts_us: int  # NO_TIME before the first measurement
    last_raw: FloatArray  # (6,) previous raw values, SI, order SIGNALS
    accepted: FloatArray  # (6,) last accepted value per signal
    accepted_ts_us: IntArray  # (6,) when it was accepted; NO_TIME = never
    same_since_us: IntArray  # (6,) since when the raw value has not changed


@dataclass(frozen=True)
class QualityOutcome:
    signal_flags: int  # bit set stored on the measurement row
    blocking: bool  # RANGE / JUMP / FROZEN on any signal (FR-7)
    gap_filled: bool  # any gap, short (interpolated) or long (held)
    long_gap: bool  # interval above gap_limit_s
    not_assessed_s: float  # time added to "time not assessed" (C7)

    @property
    def assessed(self) -> bool:
        """False -> the step adds no damage (FR-7, FR-8)."""
        return not (self.blocking or self.long_gap)


@dataclass(frozen=True)
class _Limit:
    lo: float
    hi: float
    rate: float | None  # per second, SI
    frozen_us: int | None


class QualityModel:
    """sensors.yaml in SI units, plus the fluids for the energy balance."""

    def __init__(self, sensors: Sensors, fluids: Fluids):
        self.sensors = sensors
        self.sample_interval_us = round(sensors.sample_interval_s * 1e6)
        self.gap_limit_us = round(sensors.gap_limit_s * 1e6)
        s = sensors.signals
        raw = (
            s.tube_flow_kg_s,
            s.tube_pressure_bar_g,
            s.tube_temperature_c,
            s.shell_flow_kg_s,
            s.shell_pressure_bar_g,
            s.shell_temperature_c,
        )
        self.limits = tuple(_si_limit(name, lim) for name, lim in zip(SIGNALS, raw, strict=True))
        self._fluids: tuple[Any, Any] = (
            AbstractState("HEOS", fluids.tube),
            AbstractState("HEOS", fluids.shell),
        )

    def cp(self, side: int, p_pa: float, t_k: float) -> float | None:
        try:
            st = self._fluids[side]
            st.update(CP.PT_INPUTS, p_pa, t_k)
            return float(st.cpmass())
        except ValueError:
            return None


def _si_limit(name: str, lim: SensorLimits) -> _Limit:
    if name.endswith("pressure"):
        lo, hi = lim.min * 1e5 + ATMOSPHERE_PA, lim.max * 1e5 + ATMOSPHERE_PA
        rate = None if lim.max_rate_per_s is None else lim.max_rate_per_s * 1e5
    elif name.endswith("temperature"):
        lo, hi = lim.min + KELVIN_OFFSET, lim.max + KELVIN_OFFSET
        rate = lim.max_rate_per_s
    else:
        lo, hi, rate = lim.min, lim.max, lim.max_rate_per_s
    frozen = None if lim.frozen_s is None else round(lim.frozen_s * 1e6)
    return _Limit(lo, hi, rate, frozen)


def initial_state() -> QualityState:
    n = len(SIGNALS)
    return QualityState(
        last_ts_us=NO_TIME,
        last_raw=np.zeros(n),
        accepted=np.zeros(n),
        accepted_ts_us=np.full(n, NO_TIME, dtype=np.int64),
        same_since_us=np.full(n, NO_TIME, dtype=np.int64),
    )


def _values(meas: Measurement) -> FloatArray:
    t, s = meas.tube, meas.shell
    return np.array(
        [
            t.flow_kg_s,
            t.pressure_pa_abs,
            t.temperature_k,
            s.flow_kg_s,
            s.pressure_pa_abs,
            s.temperature_k,
        ],
        dtype=np.float64,
    )


def _energy_balance_flag(qm: QualityModel, meas: Measurement) -> int:
    t, s = meas.tube, meas.shell
    if t.outlet_temperature_k is None or s.outlet_temperature_k is None:
        return 0
    dt_tube = t.temperature_k - t.outlet_temperature_k
    dt_shell = s.outlet_temperature_k - s.temperature_k
    if max(abs(dt_tube), abs(dt_shell)) < qm.sensors.energy_balance_min_delta_k:
        return 0
    cp_t = qm.cp(0, t.pressure_pa_abs, 0.5 * (t.temperature_k + t.outlet_temperature_k))
    cp_s = qm.cp(1, s.pressure_pa_abs, 0.5 * (s.temperature_k + s.outlet_temperature_k))
    if cp_t is None or cp_s is None:
        return 0
    q_tube = t.flow_kg_s * cp_t * dt_tube  # heat given by the tube fluid
    q_shell = s.flow_kg_s * cp_s * dt_shell  # heat taken by the shell fluid
    scale = max(abs(q_tube), abs(q_shell))
    if scale > 0 and abs(q_tube - q_shell) / scale > qm.sensors.energy_balance_tolerance:
        return ENERGY_BALANCE
    return 0


def check(
    qm: QualityModel, meas: Measurement, q_state: QualityState
) -> tuple[QualityOutcome, ModelInput, QualityState]:
    """spec 5.2: quality.check(meas, q_state) -> (flags, model_input, q_state)."""
    ts = meas.ts_us
    v = _values(meas)
    first = q_state.last_ts_us == NO_TIME
    interval_us = 0 if first else ts - q_state.last_ts_us

    accepted = q_state.accepted.copy()
    accepted_ts = q_state.accepted_ts_us.copy()
    same_since = q_state.same_since_us.copy()
    model_values = v.copy()
    flags = 0
    for i, lim in enumerate(qm.limits):
        x = float(v[i])
        if first or x != float(q_state.last_raw[i]):
            same_since[i] = ts
        bad = 0
        if not lim.lo <= x <= lim.hi:
            bad |= signal_bit(i, SignalFlag.RANGE)
        if lim.rate is not None and accepted_ts[i] != NO_TIME:
            elapsed_s = (ts - int(accepted_ts[i])) / 1e6
            if abs(x - float(accepted[i])) > lim.rate * elapsed_s:
                bad |= signal_bit(i, SignalFlag.JUMP)
        if lim.frozen_us is not None and ts - int(same_since[i]) > lim.frozen_us:
            bad |= signal_bit(i, SignalFlag.FROZEN)
        if bad:
            flags |= bad
            # last accepted value; before any was accepted, the value brought into range
            model_values[i] = (
                float(accepted[i]) if accepted_ts[i] != NO_TIME else min(max(x, lim.lo), lim.hi)
            )
        else:
            accepted[i] = x
            accepted_ts[i] = ts

    long_gap = interval_us > qm.gap_limit_us
    short_gap = not long_gap and interval_us > 1.5 * qm.sample_interval_us
    if long_gap:
        flags |= GAP
    elif short_gap:
        flags |= GAP_FILLED
    flags |= _energy_balance_flag(qm, meas)

    blocking = bool(flags & BLOCKING_MASK)
    interval_s = interval_us / 1e6
    outcome = QualityOutcome(
        signal_flags=flags,
        blocking=blocking,
        gap_filled=long_gap or short_gap,
        long_gap=long_gap,
        not_assessed_s=interval_s if (blocking or long_gap) else 0.0,
    )
    hold_s = max(0.0, interval_s - qm.sensors.sample_interval_s) if long_gap else 0.0
    model_input = ModelInput(
        ts_us=ts,
        tube=SideMeasurement(
            flow_kg_s=float(model_values[0]),
            pressure_pa_abs=float(model_values[1]),
            temperature_k=float(model_values[2]),
            outlet_temperature_k=meas.tube.outlet_temperature_k,
            outlet_pressure_pa_abs=meas.tube.outlet_pressure_pa_abs,
        ),
        shell=SideMeasurement(
            flow_kg_s=float(model_values[3]),
            pressure_pa_abs=float(model_values[4]),
            temperature_k=float(model_values[5]),
            outlet_temperature_k=meas.shell.outlet_temperature_k,
            outlet_pressure_pa_abs=meas.shell.outlet_pressure_pa_abs,
        ),
        hold_s=hold_s,
    )
    new_state = QualityState(
        last_ts_us=ts,
        last_raw=v,
        accepted=accepted,
        accepted_ts_us=accepted_ts,
        same_since_us=same_since,
    )
    return outcome, model_input, new_state
