from __future__ import annotations

import numpy as np

from twin.damage import rainflow


def run(history, ts=None, state=None):  # type: ignore[no-untyped-def]
    state = state or rainflow.empty(1)
    cycles = []
    for k, v in enumerate(history):
        t = ts[k] if ts is not None else k
        state, closed = rainflow.feed(state, float(v), int(t), np.array([float(v)]))
        cycles += closed
    return state, cycles


def reversals(history):  # type: ignore[no-untyped-def]
    """Independent batch reference: turning points of the whole history."""
    pts = []
    for v in history:
        if pts and v == pts[-1]:
            continue
        if len(pts) >= 2 and (pts[-1] - pts[-2]) * (v - pts[-1]) > 0:
            pts[-1] = v
        else:
            pts.append(v)
    return pts


def batch_four_point(history):  # type: ignore[no-untyped-def]
    stack, cycles = [], []
    for p in reversals(history):
        stack.append(p)
        while len(stack) >= 4:
            a, b, c, d = stack[-4:]
            if abs(b - c) <= abs(a - b) and abs(b - c) <= abs(c - d):
                cycles.append((b, c))
                del stack[-3:-1]
            else:
                break
    return cycles, stack


def test_astm_e1049_example() -> None:
    # ASTM E1049-85 Fig. 6 history; expected counts: range 3: 0.5, 4: 1.5, 6: 0.5, 8: 1.0, 9: 0.5
    history = [-2, 1, -3, 5, -1, 3, -4, 4, -2]
    state, cycles = run(history)
    counts: dict[float, float] = {}
    for c in cycles:
        r = abs(c.value_a - c.value_b)
        counts[r] = counts.get(r, 0.0) + 1.0
    for a, b in rainflow.residue_half_cycles(state):
        r = abs(state.value[a] - state.value[b])
        counts[r] = counts.get(r, 0.0) + 0.5
    assert counts == {3: 0.5, 4: 1.5, 6: 0.5, 8: 1.0, 9: 0.5}


def test_cycle_timestamps() -> None:
    _, cycles = run([-2, 1, -3, 5, -1, 3, -4, 4, -2])
    assert [(c.ts_a_us, c.ts_b_us) for c in cycles] == [(4, 5)]


def test_incremental_equals_batch_random() -> None:
    rng = np.random.default_rng(1)
    for _ in range(1000):
        n = int(rng.integers(2, 80))
        history = list(np.round(rng.normal(size=n).cumsum(), 1))
        # split at random points and continue from the returned state
        splits = sorted(rng.integers(0, n, size=3))
        state = rainflow.empty(1)
        cycles = []
        prev = 0
        for s in [*splits, n]:
            state, c = run(history[prev:s], ts=list(range(prev, s)), state=state)
            cycles += c
            prev = s
        ref_cycles, ref_stack = batch_four_point(history)
        assert [(c.value_a, c.value_b) for c in cycles] == ref_cycles
        assert list(state.value) == ref_stack


def test_residue_survives_checkpoint() -> None:
    from twin.storage import checkpoint as ck

    history = [0, 5, 1, 4, 2, 6, -1, 3]
    s1, _ = run(history[:5])
    restored = ck._decode(ck._encode(s1))  # same encoding the checkpoint uses
    s_a, c_a = run(history[5:], ts=range(5, 8), state=restored)
    s_b, c_b = run(history[5:], ts=range(5, 8), state=s1)
    assert [(c.ts_a_us, c.ts_b_us) for c in c_a] == [(c.ts_a_us, c.ts_b_us) for c in c_b]
    assert np.array_equal(s_a.value, s_b.value)
    assert np.array_equal(s_a.payload, s_b.payload)
