"""Data quality (FR-6..8, C7): each flag on a synthetic signal, flagged steps add zero damage,
time not assessed adds up to the flagged duration."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.helpers import EXCHANGER_DIR
from twin import quality as q
from twin.chain import Chain
from twin.config import load_config
from twin.model_types import Measurement, SideMeasurement
from twin.rom.library import load
from twin.units import bar_g_to_pa_abs, c_to_k
from twin.validity import Flag

CONFIG = load_config(EXCHANGER_DIR)
QM = q.QualityModel(CONFIG.sensors, CONFIG.geometry.fluids)
TUBE_T = 2  # index of tube_temperature in SIGNALS


def meas(
    t_s: float,
    tube_t: float = 180.0,
    shell_t: float = 95.0,
    tube_flow: float = 12.0,
    shell_flow: float = 30.0,
    tube_out: float | None = None,
    shell_out: float | None = None,
    jitter: bool = True,
) -> Measurement:
    """A measurement at t_s seconds. With jitter, every value moves a little each second so
    that only the signals a test holds constant can be FROZEN."""
    j = 1e-3 * (int(t_s) % 7) if jitter else 0.0
    return Measurement(
        ts_us=round(t_s * 1e6),
        tube=SideMeasurement(
            tube_flow + j,
            bar_g_to_pa_abs(20.0 + j),
            c_to_k(tube_t + j),
            None if tube_out is None else c_to_k(tube_out),
        ),
        shell=SideMeasurement(
            shell_flow + j,
            bar_g_to_pa_abs(6.0 + j),
            c_to_k(shell_t + j),
            None if shell_out is None else c_to_k(shell_out),
        ),
    )


def run(ms: list[Measurement]) -> list[tuple[q.QualityOutcome, object]]:
    state = q.initial_state()
    out = []
    for m in ms:
        outcome, mi, state = q.check(QM, m, state)
        out.append((outcome, mi))
    return out


def test_clean_signal_has_no_flags() -> None:
    for outcome, _ in run([meas(t) for t in range(30)]):
        assert outcome.signal_flags == 0
        assert outcome.assessed and outcome.not_assessed_s == 0.0


def test_range_holds_last_accepted_value() -> None:
    ms = [meas(0), meas(1, tube_t=181.0), meas(2, tube_t=400.0), meas(3, tube_t=181.5)]
    res = run(ms)
    outcome, mi = res[2]
    # 400 C is out of range and also a jump from the last accepted 181 C
    assert outcome.signal_flags == q.signal_bit(TUBE_T, q.SignalFlag.RANGE) | q.signal_bit(
        TUBE_T, q.SignalFlag.JUMP
    )
    assert outcome.blocking and not outcome.assessed
    assert outcome.not_assessed_s == 1.0
    assert mi.tube.temperature_k == ms[1].tube.temperature_k  # held
    assert mi.tube.flow_kg_s == ms[2].tube.flow_kg_s  # other signals pass through
    assert q.describe(outcome.signal_flags) == [
        "tube_temperature: RANGE",
        "tube_temperature: JUMP",
    ]
    assert res[3][0].signal_flags == 0


def test_range_on_first_measurement_is_clipped() -> None:
    ((outcome, mi),) = run([meas(0, tube_t=400.0)])
    assert outcome.blocking
    assert mi.tube.temperature_k == c_to_k(350.0)


def test_jump_until_rate_allows_the_change() -> None:
    """A real 50 K step at 20 K/s allowed: flagged after 1 s and 2 s, accepted after 3 s."""
    ms = [meas(0, jitter=False), *(meas(t, tube_t=230.0, jitter=False) for t in (1, 2, 3))]
    res = run(ms)
    jump = q.signal_bit(TUBE_T, q.SignalFlag.JUMP)
    assert [r[0].signal_flags & jump for r in res] == [0, jump, jump, 0]
    assert res[1][1].tube.temperature_k == c_to_k(180.0)
    assert res[3][1].tube.temperature_k == c_to_k(230.0)


def test_frozen_after_configured_time() -> None:
    """tube temperature constant (other signals moving); frozen_s = 900."""
    ms = [meas(t) for t in range(0, 905)]
    ms = [
        Measurement(
            m.ts_us,
            SideMeasurement(m.tube.flow_kg_s, m.tube.pressure_pa_abs, c_to_k(180.0)),
            m.shell,
        )
        for m in ms
    ]
    res = run(ms)
    frozen = q.signal_bit(TUBE_T, q.SignalFlag.FROZEN)
    flagged = [i for i, (o, _) in enumerate(res) if o.signal_flags & frozen]
    assert flagged == list(range(901, 905))
    assert all(res[i][0].signal_flags == frozen for i in flagged)


def test_short_gap_interpolated_and_assessed() -> None:
    res = run([meas(0), meas(1), meas(6), meas(7)])
    outcome, mi = res[2]
    assert outcome.signal_flags == q.GAP_FILLED
    assert outcome.gap_filled and not outcome.long_gap and outcome.assessed
    assert outcome.not_assessed_s == 0.0 and mi.hold_s == 0.0
    assert res[3][0].signal_flags == 0


def test_long_gap_held_and_not_assessed() -> None:
    res = run([meas(0), meas(1), meas(31), meas(32)])
    outcome, mi = res[2]
    assert outcome.signal_flags == q.GAP
    assert outcome.long_gap and not outcome.assessed and not outcome.blocking
    assert outcome.not_assessed_s == 30.0
    assert mi.hold_s == 29.0  # held over the gap, ramped over the last sample interval


def test_energy_balance() -> None:
    """Tube 12 kg/s 180 -> 150 C gives about 1.59 MW; shell 30 kg/s from 95 C takes it with an
    outlet of about 107 C (within 10 %); an outlet of 100 C is far off."""
    ok, bad, small, missing = run(
        [
            meas(0, tube_out=150.0, shell_out=107.0),
            meas(1, tube_out=150.0, shell_out=100.0),
            meas(2, tube_out=179.0, shell_out=95.5),  # both changes below 2 K: no check
            meas(3, tube_out=150.0),
        ]
    )
    assert ok[0].signal_flags == 0
    assert bad[0].signal_flags == q.ENERGY_BALANCE
    assert not bad[0].blocking  # information only (FR-7 lists the blocking flags)
    assert small[0].signal_flags == 0
    assert missing[0].signal_flags == 0


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.tuples(st.sampled_from([1.0, 2.0, 5.0, 10.0, 11.0, 60.0]), st.booleans()),
        min_size=1,
        max_size=40,
    )
)
def test_time_not_assessed_adds_up(steps: list[tuple[float, bool]]) -> None:
    """Sum of not_assessed_s = sum of the intervals of flagged steps and of gaps over 10 s."""
    t = 0.0
    ms = [meas(t)]
    expected = 0.0
    for interval, spike in steps:
        t += interval
        ms.append(meas(t, tube_t=500.0 if spike else 180.0))
        if spike or interval > CONFIG.sensors.gap_limit_s:
            expected += interval
    res = run(ms)
    assert sum(o.not_assessed_s for o, _ in res) == expected


def test_flagged_steps_add_zero_damage(rom_root: Path) -> None:
    """Through the whole chain: a step with a flagged input closes no cycle, adds no damage,
    carries FROM_FLAGGED_INPUT, and its interval goes to time not assessed."""
    lib = load(rom_root / CONFIG.rom_dir_name, tuple(loc.id for loc in CONFIG.geometry.locations))
    chain = Chain(CONFIG, lib)
    rng = np.random.default_rng(3)
    spikes = set(range(37, 900, 37))
    state = None
    prev_fatigue = None
    cycles_total = 0
    for k in range(900):
        tube_t = 150.0 + 40.0 * np.sin(k / 15.0) + float(rng.normal(0, 2.0))
        m = meas(k, tube_t=500.0 if k in spikes else tube_t, shell_t=90.0 + 5 * np.sin(k / 50.0))
        state, out = chain.step(state, m)
        fatigue = [d.fatigue for d in out.damage]
        cycles_total += len(out.cycles)
        if k in spikes:
            assert out.cycles == []
            assert fatigue == prev_fatigue
            assert all(f & Flag.FROM_FLAGGED_INPUT for f in out.flags)
        else:
            assert not any(f & Flag.FROM_FLAGGED_INPUT for f in out.flags)
        prev_fatigue = fatigue
    assert cycles_total > 20  # the history did close cycles between the spikes
    assert all(d.time_not_assessed_s == float(len(spikes)) for d in out.damage)
