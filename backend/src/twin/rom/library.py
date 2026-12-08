"""Load and validate a step-response library (manifest.json + responses.npz, FR-43).

Arrays in responses.npz:

* ``time_s``             (T,)                  time since the unit step, starts at 0, increasing
* ``step``               (L, 2, Ft, Fs, 7, T)  response to a 1 K step of each input
                                               (0 = tube fluid temperature, 1 = shell fluid
                                               temperature) at flow level (Ft, Fs); components
                                               0..5 are stresses in Pa/K (STRESS_COMPONENTS
                                               order), 6 is the metal temperature in K/K.
                                               The last sample is the settled value G_inf.
* ``pressure``           (L, 2, 6)             stress in Pa per Pa of gauge pressure, per side
* ``pressure_membrane``  (L, 2)                primary membrane stress per Pa of gauge pressure
* ``htc_tube_w_m2k``     (L, Ft)               tube-side heat transfer coefficient per level
* ``htc_shell_w_m2k``    (L, Fs)               shell-side heat transfer coefficient per level
* ``windows_s``          (L, 2)                window length per location and input (FR-19)
* ``directions``         (L, 3)                rainflow direction n per location (FR-22)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from twin.model_types import FloatArray

FORMAT_VERSION = 1
INPUTS = ("tube_temperature", "shell_temperature")
COMPONENTS = ("sxx", "syy", "szz", "sxy", "syz", "sxz", "metal_temperature")
ARRAYS = (
    "time_s",
    "step",
    "pressure",
    "pressure_membrane",
    "htc_tube_w_m2k",
    "htc_shell_w_m2k",
    "windows_s",
    "directions",
)


class LibraryError(Exception):
    pass


@dataclass(frozen=True)
class RomLibrary:
    manifest: dict[str, Any]
    manifest_bytes: bytes
    locations: tuple[str, ...]
    reference_temperature_k: float
    time_s: FloatArray
    step: FloatArray
    pressure: FloatArray
    pressure_membrane: FloatArray
    htc_tube_w_m2k: FloatArray
    htc_shell_w_m2k: FloatArray
    windows_s: FloatArray
    directions: FloatArray
    folder: Path

    @property
    def g_inf(self) -> FloatArray:
        """Settled values, shape (L, 2, Ft, Fs, 7)."""
        return self.step[..., -1]


def validate_arrays(arrays: dict[str, FloatArray], n_locations: int) -> None:
    for name in ARRAYS:
        if name not in arrays:
            raise LibraryError(f"responses.npz has no array '{name}'")
    t = arrays["time_s"]
    step = arrays["step"]
    if t.ndim != 1 or t[0] != 0.0 or np.any(np.diff(t) <= 0):
        raise LibraryError("time_s must start at 0 and increase strictly")
    if step.ndim != 6 or step.shape[0] != n_locations or step.shape[1] != 2:
        raise LibraryError(f"step has shape {step.shape}, expected (L, 2, Ft, Fs, 7, T)")
    _, _, ft, fs, c, nt = step.shape
    if c != len(COMPONENTS) or nt != t.shape[0]:
        raise LibraryError(f"step has shape {step.shape}, inconsistent with time_s")
    expected = {
        "pressure": (n_locations, 2, 6),
        "pressure_membrane": (n_locations, 2),
        "htc_tube_w_m2k": (n_locations, ft),
        "htc_shell_w_m2k": (n_locations, fs),
        "windows_s": (n_locations, 2),
        "directions": (n_locations, 3),
    }
    for name, shape in expected.items():
        if arrays[name].shape != shape:
            raise LibraryError(f"{name} has shape {arrays[name].shape}, expected {shape}")
    for name in ARRAYS:
        if not np.all(np.isfinite(arrays[name])):
            raise LibraryError(f"{name} contains NaN or infinity")
    if np.any(arrays["windows_s"] > t[-1]):
        raise LibraryError("a window is longer than the stored time grid")


def load(folder: Path, expected_locations: tuple[str, ...] | None = None) -> RomLibrary:
    manifest_path = folder / "manifest.json"
    npz_path = folder / "responses.npz"
    if not manifest_path.exists() or not npz_path.exists():
        raise LibraryError(
            f"No step-response library in {folder}. "
            "Run `uv run --project precompute precompute synthetic` (or `precompute build`) first."
        )
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("format_version") != FORMAT_VERSION:
        raise LibraryError(
            f"{manifest_path}: format_version {manifest.get('format_version')} "
            f"is not {FORMAT_VERSION}; rerun the precompute"
        )
    locations = tuple(manifest["locations"])
    if expected_locations is not None and locations != expected_locations:
        raise LibraryError(
            f"library locations {locations} do not match geometry.yaml {expected_locations}"
        )
    with np.load(npz_path, allow_pickle=False) as npz:
        arrays = {name: np.asarray(npz[name], dtype=np.float64) for name in npz.files}
    validate_arrays(arrays, len(locations))
    return RomLibrary(
        manifest=manifest,
        manifest_bytes=manifest_bytes,
        locations=locations,
        reference_temperature_k=float(manifest["reference_temperature_c"]) + 273.15,
        time_s=arrays["time_s"],
        step=arrays["step"],
        pressure=arrays["pressure"],
        pressure_membrane=arrays["pressure_membrane"],
        htc_tube_w_m2k=arrays["htc_tube_w_m2k"],
        htc_shell_w_m2k=arrays["htc_shell_w_m2k"],
        windows_s=arrays["windows_s"],
        directions=arrays["directions"],
        folder=folder,
    )
