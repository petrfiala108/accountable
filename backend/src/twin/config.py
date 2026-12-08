"""Load and validate the YAML configuration files and compute the two fingerprints.

* ROM key: SHA-256 of geometry.yaml + materials.yaml + PRECOMPUTE_VERSION. It names the
  folder data/rom/<rom_key>/ (plan decision 1).
* Run fingerprint: SHA-256 of the ROM key + calibration.yaml + sensors.yaml + manifest.json.
  It is stored in the database and guards the damage history (FR-33).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

# Bump when the precompute changes the meaning or layout of the step-response library.
PRECOMPUTE_VERSION = "1"
ROM_KEY_LENGTH = 16  # hex characters used for the folder name


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- geometry.yaml ------------------------------------------------------------------------


class Cylinder(Strict):
    inner_diameter_mm: float = Field(gt=0)
    thickness_mm: float = Field(gt=0)
    length_mm: float = Field(gt=0)


class Tubesheet(Strict):
    thickness_mm: float = Field(gt=0)


class Tubes(Strict):
    count: int = Field(gt=0)
    outer_diameter_mm: float = Field(gt=0)
    wall_mm: float = Field(gt=0)


class Fluids(Strict):
    tube: str
    shell: str


class LocationBCRef(Strict):
    segment: int = Field(ge=0)


class Location(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    position_mm: tuple[float, float, float]
    part: str
    stress_type: Literal["structural", "total"]
    weld_class: int | None = None
    surface: str | None = None
    thickness_mm: float = Field(gt=0)
    bc: LocationBCRef

    @model_validator(mode="after")
    def _weld_or_surface(self) -> Location:
        if self.stress_type == "structural" and self.weld_class is None:
            raise ValueError(f"location {self.id}: a structural location needs weld_class")
        if self.stress_type == "total" and self.surface is None:
            raise ValueError(f"location {self.id}: a total-stress location needs surface")
        return self


class FlowLevels(Strict):
    tube_kg_s: list[float] = Field(min_length=1)
    shell_kg_s: list[float] = Field(min_length=1)


class SideDesign(Strict):
    flow_kg_s: float = Field(gt=0)
    pressure_bar_g: float
    temperature_c: float


class Design(Strict):
    tube: SideDesign
    shell: SideDesign


class Geometry(Strict):
    name: str
    version: int
    example: bool
    shell: Cylinder
    channel: Cylinder
    tubesheet: Tubesheet
    tubes: Tubes
    fluids: Fluids
    materials: dict[str, str]
    segments: int = Field(ge=2, le=200)
    locations: list[Location] = Field(min_length=1)
    flow_levels: FlowLevels
    design: Design

    @model_validator(mode="after")
    def _check_refs(self) -> Geometry:
        ids = [loc.id for loc in self.locations]
        if len(set(ids)) != len(ids):
            raise ValueError("location ids must be unique")
        for loc in self.locations:
            if loc.part not in self.materials:
                raise ValueError(f"location {loc.id}: part '{loc.part}' has no entry in materials")
            if loc.bc.segment >= self.segments:
                raise ValueError(
                    f"location {loc.id}: segment {loc.bc.segment} is outside 0..{self.segments - 1}"
                )
        for side in ("tube_kg_s", "shell_kg_s"):
            levels = getattr(self.flow_levels, side)
            if any(b <= a for a, b in zip(levels, levels[1:], strict=False)) or levels[0] <= 0:
                raise ValueError(f"flow_levels.{side} must be positive and strictly increasing")
        return self


# --- materials.yaml -----------------------------------------------------------------------


class Grade(Strict):
    standard: str
    reference_temperature_c: float
    temperature_c: list[float] = Field(min_length=2)
    rp02_mpa: list[float]
    e_gpa: list[float]
    alpha_per_k_e6: list[float]

    @model_validator(mode="after")
    def _tables(self) -> Grade:
        n = len(self.temperature_c)
        for name in ("rp02_mpa", "e_gpa", "alpha_per_k_e6"):
            if len(getattr(self, name)) != n:
                raise ValueError(f"{name} must have {n} values, one per temperature_c")
        t = self.temperature_c
        if any(b <= a for a, b in zip(t, t[1:], strict=False)):
            raise ValueError("temperature_c must be strictly increasing")
        return self


class Materials(Strict):
    grades: dict[str, Grade]


# --- calibration.yaml ---------------------------------------------------------------------


class ZoneFactors(Strict):
    bundle: float = Field(gt=0)
    nozzle: float = Field(gt=0)
    tubesheet: float = Field(gt=0)


class CalibrationFactors(Strict):
    tube: ZoneFactors
    shell: ZoneFactors


class Calibration(Strict):
    version: int = Field(ge=0)
    date: str | None
    fitted_on: str | None
    valid_range: dict[str, dict[str, tuple[float, float]]] | None
    factors: CalibrationFactors


# --- loading ------------------------------------------------------------------------------


class ConfigError(Exception):
    """A configuration file is missing or invalid. The message is meant for the user."""


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise ConfigError(f"{path} not found") from exc


def _normalise(raw: bytes) -> bytes:
    # The same file checked out with CRLF line endings must give the same fingerprint.
    return raw.replace(b"\r\n", b"\n")


def _parse[M: BaseModel](model: type[M], raw: bytes, path: Path) -> M:
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML ({exc})") from exc
    try:
        return model.model_validate(data)
    except Exception as exc:  # pydantic.ValidationError carries the field paths
        raise ConfigError(f"{path}: {exc}") from exc


def sha256_hex(*parts: bytes) -> str:
    h = hashlib.sha256()
    for part in parts:
        h.update(len(part).to_bytes(8, "big"))
        h.update(part)
    return h.hexdigest()


@dataclass(frozen=True)
class Config:
    geometry: Geometry
    materials: Materials
    calibration: Calibration
    exchanger_dir: Path
    rom_key: str
    raw: dict[str, bytes]

    @property
    def rom_dir_name(self) -> str:
        return self.rom_key[:ROM_KEY_LENGTH]

    def grade_for(self, part: str) -> Grade:
        return self.materials.grades[self.geometry.materials[part]]

    def run_fingerprint(self, manifest_bytes: bytes) -> str:
        return sha256_hex(
            self.rom_key.encode(),
            self.raw["calibration"],
            self.raw["sensors"],
            _normalise(manifest_bytes),
        )


def compute_rom_key(geometry_raw: bytes, materials_raw: bytes) -> str:
    return sha256_hex(
        _normalise(geometry_raw), _normalise(materials_raw), PRECOMPUTE_VERSION.encode()
    )


def load_config(exchanger_dir: Path) -> Config:
    paths = {
        name: exchanger_dir / f"{name}.yaml" for name in ("geometry", "materials", "calibration")
    }
    raw = {name: _normalise(_read(p)) for name, p in paths.items()}
    sensors_path = exchanger_dir / "sensors.yaml"
    raw["sensors"] = _normalise(sensors_path.read_bytes()) if sensors_path.exists() else b""

    geometry = _parse(Geometry, raw["geometry"], paths["geometry"])
    materials = _parse(Materials, raw["materials"], paths["materials"])
    calibration = _parse(Calibration, raw["calibration"], paths["calibration"])

    for part, grade in geometry.materials.items():
        if grade not in materials.grades:
            raise ConfigError(
                f"{paths['geometry']}: part '{part}' uses grade '{grade}', "
                f"which is not in {paths['materials']}"
            )

    return Config(
        geometry=geometry,
        materials=materials,
        calibration=calibration,
        exchanger_dir=exchanger_dir,
        rom_key=compute_rom_key(raw["geometry"], raw["materials"]),
        raw=raw,
    )
