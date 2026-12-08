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
BAFFLE_LENGTH_TOLERANCE = 0.02  # baffle spacings must add up to the shell length within 2 %


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _increasing(values: list[float]) -> bool:
    return all(b > a for a, b in zip(values, values[1:], strict=False))


# --- geometry.yaml (spec 6.1) -------------------------------------------------------------


class Cylinder(Strict):
    inner_diameter_mm: float = Field(gt=0)
    thickness_mm: float = Field(gt=0)
    length_mm: float = Field(gt=0)


class SimplifiedTubesheet(Strict):
    """Equivalent solid plate for the simplified STEP (EN 13445-3 Clause 13)."""

    e_ratio: float = Field(gt=0, le=1)  # E* / E
    nu: float = Field(gt=0, lt=0.5)  # nu*


class Tubesheet(Strict):
    thickness_mm: float = Field(gt=0)
    type: Literal["fixed"]
    simplified_equivalent: SimplifiedTubesheet


class Tubes(Strict):
    count: int = Field(gt=0)
    outer_diameter_mm: float = Field(gt=0)
    wall_mm: float = Field(gt=0)
    pitch_mm: float = Field(gt=0)
    # 60 deg (rotated triangular) is not supported: the Bell-Delaware factors used here are
    # tabulated for 30, 45 and 90 deg only.
    layout_deg: Literal[30, 45, 90]
    passes: int = Field(ge=1, le=8)
    joint: Literal["expanded", "welded", "both"]

    @model_validator(mode="after")
    def _check(self) -> Tubes:
        if 2 * self.wall_mm >= self.outer_diameter_mm:
            raise ValueError("tubes.wall_mm must be less than half of outer_diameter_mm")
        if self.pitch_mm <= self.outer_diameter_mm:
            raise ValueError("tubes.pitch_mm must be larger than outer_diameter_mm")
        if self.count % self.passes:
            raise ValueError("tubes.count must be divisible by tubes.passes")
        return self


class Baffles(Strict):
    """Segmental baffles and the clearances used by Bell-Delaware (all diametral, mm)."""

    count: int = Field(ge=1)
    spacing_mm: float = Field(gt=0)  # central spacing
    inlet_spacing_mm: float = Field(gt=0)
    outlet_spacing_mm: float = Field(gt=0)
    cut_percent: float = Field(ge=15, le=45)  # of the shell inner diameter
    shell_to_baffle_clearance_mm: float = Field(ge=0)
    tube_to_baffle_clearance_mm: float = Field(ge=0)
    bundle_to_shell_clearance_mm: float = Field(gt=0)  # shell ID - outer tube limit
    sealing_strip_pairs: int = Field(ge=0)


class Nozzle(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    side: Literal["tube", "shell"]
    role: Literal["inlet", "outlet"]
    inner_diameter_mm: float = Field(gt=0)
    thickness_mm: float = Field(gt=0)
    position_mm: tuple[float, float, float]
    orientation: tuple[float, float, float]  # direction of the nozzle axis, outwards


class Fluids(Strict):
    tube: str
    shell: str


class SegmentRef(Strict):
    """Boundary conditions from 1D segment `segment` (0 at x = 0) and tube pass `tube_pass`."""

    segment: int = Field(ge=0)
    tube_pass: int = Field(default=0, ge=0)


class NozzleRef(Strict):
    """Boundary conditions from a nozzle (pipe flow at the nozzle diameter)."""

    nozzle: str


class Location(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    position_mm: tuple[float, float, float]
    part: str
    stress_type: Literal["structural", "total"]
    weld_class: int | None = None
    surface: str | None = None
    thickness_mm: float = Field(gt=0)
    bc: SegmentRef | NozzleRef

    @model_validator(mode="after")
    def _weld_or_surface(self) -> Location:
        if self.stress_type == "structural" and self.weld_class is None:
            raise ValueError(f"location {self.id}: a structural location needs weld_class")
        if self.stress_type == "total" and self.surface is None:
            raise ValueError(f"location {self.id}: a total-stress location needs surface")
        return self

    @property
    def zone(self) -> Literal["bundle", "nozzle", "tubesheet"]:
        """Calibration zone (calibration.yaml factors)."""
        if isinstance(self.bc, NozzleRef):
            return "nozzle"
        return "tubesheet" if self.part == "tubesheet" else "bundle"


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
    baffles: Baffles
    nozzles: list[Nozzle] = Field(min_length=4)
    fluids: Fluids
    materials: dict[str, str]
    segments: int = Field(ge=2, le=200)
    locations: list[Location] = Field(min_length=1)
    flow_levels: FlowLevels
    design: Design

    def nozzle(self, side: str, role: str) -> Nozzle:
        return next(n for n in self.nozzles if n.side == side and n.role == role)

    def nozzle_by_id(self, nozzle_id: str) -> Nozzle:
        return next(n for n in self.nozzles if n.id == nozzle_id)

    @model_validator(mode="after")
    def _check_refs(self) -> Geometry:
        ids = [loc.id for loc in self.locations]
        if len(set(ids)) != len(ids):
            raise ValueError("location ids must be unique")
        nozzle_ids = [n.id for n in self.nozzles]
        if len(set(nozzle_ids)) != len(nozzle_ids):
            raise ValueError("nozzle ids must be unique")
        for side in ("tube", "shell"):
            for role in ("inlet", "outlet"):
                count = sum(1 for n in self.nozzles if n.side == side and n.role == role)
                if count != 1:
                    raise ValueError(f"need exactly one {side} {role} nozzle, found {count}")
        if (
            self.nozzle("shell", "inlet").position_mm[0]
            == self.nozzle("shell", "outlet").position_mm[0]
        ):
            raise ValueError("shell inlet and outlet nozzles need different x positions")
        for loc in self.locations:
            if loc.part not in self.materials:
                raise ValueError(f"location {loc.id}: part '{loc.part}' has no entry in materials")
            if isinstance(loc.bc, SegmentRef):
                if loc.bc.segment >= self.segments:
                    raise ValueError(
                        f"location {loc.id}: segment {loc.bc.segment} is outside "
                        f"0..{self.segments - 1}"
                    )
                dx = self.shell.length_mm / self.segments
                x = loc.position_mm[0]
                tol = 1e-6 * self.shell.length_mm
                if not loc.bc.segment * dx - tol <= x <= (loc.bc.segment + 1) * dx + tol:
                    raise ValueError(
                        f"location {loc.id}: x = {x:g} mm is not in segment {loc.bc.segment} "
                        f"({loc.bc.segment * dx:g}..{(loc.bc.segment + 1) * dx:g} mm)"
                    )
                if loc.bc.tube_pass >= self.tubes.passes:
                    raise ValueError(
                        f"location {loc.id}: tube_pass {loc.bc.tube_pass} is outside "
                        f"0..{self.tubes.passes - 1}"
                    )
            elif loc.bc.nozzle not in nozzle_ids:
                raise ValueError(f"location {loc.id}: unknown nozzle '{loc.bc.nozzle}'")
        if "tubes" not in self.materials:
            raise ValueError("materials needs an entry for 'tubes' (the 1D model's wall)")
        for side in ("tube_kg_s", "shell_kg_s"):
            levels = getattr(self.flow_levels, side)
            if not _increasing(levels) or levels[0] <= 0:
                raise ValueError(f"flow_levels.{side} must be positive and strictly increasing")
        b = self.baffles
        total = b.inlet_spacing_mm + b.outlet_spacing_mm + (b.count - 1) * b.spacing_mm
        if abs(total - self.shell.length_mm) > BAFFLE_LENGTH_TOLERANCE * self.shell.length_mm:
            raise ValueError(
                f"baffle spacings add up to {total:g} mm, but shell.length_mm is "
                f"{self.shell.length_mm:g} mm"
            )
        if b.bundle_to_shell_clearance_mm >= self.shell.inner_diameter_mm - self.tubes.pitch_mm:
            raise ValueError("baffles.bundle_to_shell_clearance_mm leaves no room for the bundle")
        return self


# --- materials.yaml (spec 6.2) ------------------------------------------------------------

_GRADE_TABLES = ("rp02_mpa", "e_gpa", "alpha_per_k_e6", "lambda_w_mk", "cp_j_kgk")


class Grade(Strict):
    standard: str
    reference_temperature_c: float
    density_kg_m3: float = Field(gt=0)
    temperature_c: list[float] = Field(min_length=2)
    rp02_mpa: list[float]
    e_gpa: list[float]
    alpha_per_k_e6: list[float]
    lambda_w_mk: list[float]  # thermal conductivity
    cp_j_kgk: list[float]  # specific heat

    @model_validator(mode="after")
    def _tables(self) -> Grade:
        n = len(self.temperature_c)
        for name in _GRADE_TABLES:
            values = getattr(self, name)
            if len(values) != n:
                raise ValueError(f"{name} must have {n} values, one per temperature_c")
            if any(v <= 0 for v in values) and name != "alpha_per_k_e6":
                raise ValueError(f"{name} must be positive")
        if not _increasing(self.temperature_c):
            raise ValueError("temperature_c must be strictly increasing")
        return self


class Materials(Strict):
    grades: dict[str, Grade]


# --- calibration.yaml (spec 6.3) ----------------------------------------------------------


class ZoneFactors(Strict):
    bundle: float = Field(gt=0)
    nozzle: float = Field(gt=0)
    tubesheet: float = Field(gt=0)


class CalibrationFactors(Strict):
    tube: ZoneFactors
    shell: ZoneFactors


class SideRange(Strict):
    flow_kg_s: tuple[float, float]
    pressure_bar_g: tuple[float, float]
    temperature_c: tuple[float, float]


class ValidRange(Strict):
    tube: SideRange
    shell: SideRange


class Calibration(Strict):
    version: int = Field(ge=0)
    date: str | None
    fitted_on: str | None
    valid_range: ValidRange | None
    factors: CalibrationFactors

    @model_validator(mode="after")
    def _range_when_calibrated(self) -> Calibration:
        if self.version > 0 and self.valid_range is None:
            raise ValueError("a calibration with version > 0 needs valid_range")
        return self


# --- sensors.yaml (spec 6.4) --------------------------------------------------------------


class SensorLimits(Strict):
    """Limits in the signal's API unit (kg/s, bar g or degC; rates per second)."""

    min: float
    max: float
    max_rate_per_s: float | None = Field(default=None, gt=0)  # JUMP; null = no check
    frozen_s: float | None = Field(default=None, gt=0)  # FROZEN; null = no check

    @model_validator(mode="after")
    def _order(self) -> SensorLimits:
        if self.max <= self.min:
            raise ValueError("max must be larger than min")
        return self


class SensorSignals(Strict):
    tube_flow_kg_s: SensorLimits
    tube_pressure_bar_g: SensorLimits
    tube_temperature_c: SensorLimits
    shell_flow_kg_s: SensorLimits
    shell_pressure_bar_g: SensorLimits
    shell_temperature_c: SensorLimits


class Sensors(Strict):
    sample_interval_s: float = Field(gt=0)  # nominal; a longer interval is a gap
    gap_limit_s: float = Field(gt=0)  # FR-8: up to this, interpolate; longer, hold
    energy_balance_tolerance: float = Field(gt=0, lt=1)  # share of the larger duty (FR-6)
    energy_balance_min_delta_k: float = Field(ge=0)  # no check below this temperature change
    signals: SensorSignals

    @model_validator(mode="after")
    def _gap(self) -> Sensors:
        if self.gap_limit_s < self.sample_interval_s:
            raise ValueError("gap_limit_s must be at least sample_interval_s")
        return self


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
    sensors: Sensors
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
    names = ("geometry", "materials", "calibration", "sensors")
    paths = {name: exchanger_dir / f"{name}.yaml" for name in names}
    raw = {name: _normalise(_read(p)) for name, p in paths.items()}

    geometry = _parse(Geometry, raw["geometry"], paths["geometry"])
    materials = _parse(Materials, raw["materials"], paths["materials"])
    calibration = _parse(Calibration, raw["calibration"], paths["calibration"])
    sensors = _parse(Sensors, raw["sensors"], paths["sensors"])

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
        sensors=sensors,
        exchanger_dir=exchanger_dir,
        rom_key=compute_rom_key(raw["geometry"], raw["materials"]),
        raw=raw,
    )
