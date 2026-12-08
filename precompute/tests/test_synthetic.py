from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from twin.config import load_config
from twin.rom.library import load

from precompute import synthetic
from precompute.library import principal_direction, settling_time

EXCHANGER = Path(__file__).resolve().parents[2] / "data" / "exchanger"


def test_library_format_valid(tmp_path: Path) -> None:
    config = load_config(EXCHANGER)
    folder = synthetic.build(config, tmp_path)
    assert folder.name == config.rom_dir_name
    lib = load(folder, tuple(loc.id for loc in config.geometry.locations))
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["kind"] == "synthetic"
    assert manifest["rom_key"] == config.rom_key
    assert manifest["locations"] == list(lib.locations)
    assert manifest["time_points"] == lib.time_s.size
    ft = len(config.geometry.flow_levels.tube_kg_s)
    fs = len(config.geometry.flow_levels.shell_kg_s)
    assert lib.step.shape == (4, 2, ft, fs, 7, lib.time_s.size)
    for li, loc in enumerate(lib.locations):
        assert manifest["windows_s"][loc]["tube_temperature"] == lib.windows_s[li, 0]
        assert np.allclose(manifest["directions"][loc], lib.directions[li])
        assert math.isclose(float(np.linalg.norm(lib.directions[li])), 1.0)


def test_windows_follow_fr19(tmp_path: Path) -> None:
    config = load_config(EXCHANGER)
    arrays, tau = synthetic.build_arrays(config)
    # r(t) = 1 - exp(-t/tau) stored up to T; settled when r(T) - r(t) <= 1 % of r(T),
    # i.e. exp(-t/tau) <= 0.01 + 0.99 exp(-T/tau); window = 1.5 x the next grid time
    t_end = arrays["time_s"][-1]
    t0 = tau[:, :, 0, 0]
    settle = -t0 * np.log(0.01 + 0.99 * np.exp(-t_end / t0))
    assert np.allclose(arrays["windows_s"], 1.5 * np.ceil(settle), atol=1.5)


def test_metal_temperature_weights_sum_to_one() -> None:
    arrays, _ = synthetic.build_arrays(load_config(EXCHANGER))
    g_inf = arrays["step"][..., -1]  # (L, 2, Ft, Fs, 7)
    total = g_inf[:, 0, :, :, 6] + g_inf[:, 1, :, :, 6]
    end = arrays["time_s"][-1]
    assert np.all(np.abs(total - 1.0) < 1e-3 + math.exp(-end / 400.0))


def test_settling_and_direction_helpers() -> None:
    t = np.arange(0.0, 101.0)
    r = np.vstack([1.0 - np.exp(-t / 10.0)])
    assert settling_time(t, r) == math.ceil(10.0 * math.log(100.0))
    step = np.zeros((2, 1, 1, 7, 3))
    step[0, 0, 0, 1, :] = [0.0, 5.0, 5.0]  # syy dominates
    assert np.allclose(principal_direction(step), [0.0, 1.0, 0.0])
