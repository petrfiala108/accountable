"""Write a step-response library in the format twin.rom.library reads (FR-43), and the
helpers shared by the synthetic and the CalculiX precompute (windows FR-19, directions FR-22).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
from twin.config import PRECOMPUTE_VERSION, Config
from twin.rom.library import ARRAYS, COMPONENTS, FORMAT_VERSION, INPUTS, validate_arrays

Array = npt.NDArray[np.float64]

SETTLE_TOLERANCE = 0.01  # FR-19: within 1 % of the final value
WINDOW_MARGIN = 1.5


def settling_time(time_s: Array, response: Array) -> float:
    """Time after which every component stays within 1 % of its peak magnitude around its final
    value. response has shape (C, T)."""
    final = response[:, -1:]
    peak = np.max(np.abs(response), axis=1, keepdims=True)
    scale = np.where(peak > 0, peak, 1.0)
    outside = np.any(np.abs(response - final) > SETTLE_TOLERANCE * scale, axis=0)
    idx = np.nonzero(outside)[0]
    if idx.size == 0:
        return 0.0
    last = int(idx[-1])
    return float(time_s[min(last + 1, len(time_s) - 1)])


def window_lengths(time_s: Array, step: Array) -> Array:
    """FR-19: per location and input, settling time at the lowest flow level x 1.5.
    step has shape (L, 2, Ft, Fs, 7, T). Returns (L, 2)."""
    n_loc, n_in = step.shape[:2]
    out = np.zeros((n_loc, n_in))
    for li in range(n_loc):
        for i in range(n_in):
            out[li, i] = WINDOW_MARGIN * settling_time(time_s, step[li, i, 0, 0])
    return np.minimum(out, time_s[-1])


def principal_direction(step: Array) -> Array:
    """FR-22: first principal direction of the step response with the largest stress range.
    step has shape (2, Ft, Fs, 7, T) for one location. Returns a unit vector (3,)."""
    best = None
    best_range = -1.0
    for i in range(step.shape[0]):
        s = step[i, 0, 0, :6, :]  # lowest flow level
        for k in range(s.shape[1]):
            sxx, syy, szz, sxy, syz, sxz = s[:, k]
            t = np.array([[sxx, sxy, sxz], [sxy, syy, syz], [sxz, syz, szz]])
            w, v = np.linalg.eigh(t)
            j = int(np.argmax(np.abs(w)))
            if abs(w[j]) > best_range:
                best_range = abs(w[j])
                best = v[:, j]
    assert best is not None
    n = best / np.linalg.norm(best)
    # Fixed sign convention so the direction is reproducible.
    if n[int(np.argmax(np.abs(n)))] < 0:
        n = -n
    return n


def write(
    folder: Path,
    config: Config,
    arrays: dict[str, Array],
    kind: str,
    extra: dict[str, Any] | None = None,
) -> Path:
    locations = tuple(loc.id for loc in config.geometry.locations)
    validate_arrays(arrays, len(locations))
    folder.mkdir(parents=True, exist_ok=True)
    np.savez(folder / "responses.npz", **{name: arrays[name] for name in ARRAYS})
    manifest = {
        "format_version": FORMAT_VERSION,
        "kind": kind,
        "rom_key": config.rom_key,
        "precompute_version": PRECOMPUTE_VERSION,
        "created": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "exchanger": config.geometry.name,
        "example": config.geometry.example,
        "locations": list(locations),
        "inputs": list(INPUTS),
        "components": list(COMPONENTS),
        "flow_levels": config.geometry.flow_levels.model_dump(),
        "reference_temperature_c": 20.0,
        "time_points": int(arrays["time_s"].shape[0]),
        "time_end_s": float(arrays["time_s"][-1]),
        "windows_s": {
            loc: dict(zip(INPUTS, map(float, arrays["windows_s"][li]), strict=True))
            for li, loc in enumerate(locations)
        },
        "directions": {
            loc: [float(x) for x in arrays["directions"][li]] for li, loc in enumerate(locations)
        },
        "stress_types": {loc.id: loc.stress_type for loc in config.geometry.locations},
        "units": {
            "step_stress": "Pa per K",
            "step_metal_temperature": "K per K",
            "pressure": "Pa per Pa gauge",
            "htc": "W/m2K",
        },
        **(extra or {}),
    }
    # Fixed key order and no timestamps inside the arrays -> stable fingerprint per build.
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return folder
