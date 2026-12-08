"""Validity flags on every stored result (FR-29, FR-30)."""

from __future__ import annotations

from enum import IntFlag


class Flag(IntFlag):
    FROM_FLAGGED_INPUT = 1 << 0
    GAP_FILLED = 1 << 1
    UNKNOWN_INITIAL_STATE = 1 << 2
    OUT_OF_ROM_RANGE = 1 << 3
    OUT_OF_CALIBRATED_RANGE = 1 << 4
    UNCALIBRATED = 1 << 5
    PHASE_CHANGE_RISK = 1 << 6
    CREEP_DATA_CLAMPED = 1 << 7
    PLASTICITY_CORRECTION = 1 << 8


BLOCKING = (
    Flag.FROM_FLAGGED_INPUT
    | Flag.GAP_FILLED
    | Flag.UNKNOWN_INITIAL_STATE
    | Flag.OUT_OF_ROM_RANGE
    | Flag.OUT_OF_CALIBRATED_RANGE
    | Flag.UNCALIBRATED
    | Flag.PHASE_CHANGE_RISK
    | Flag.CREEP_DATA_CLAMPED
)
INFORMATION = Flag.PLASTICITY_CORRECTION

# Plain-English reasons (brand tone; spec 9.2). The exact method is in METHOD.
REASON: dict[Flag, str] = {
    Flag.FROM_FLAGGED_INPUT: "Sensor value flagged",
    Flag.GAP_FILLED: "Data gap filled",
    Flag.UNKNOWN_INITIAL_STATE: "Start-up: history still filling",
    Flag.OUT_OF_ROM_RANGE: "Outside precomputed flows",
    Flag.OUT_OF_CALIBRATED_RANGE: "Outside calibrated range",
    Flag.UNCALIBRATED: "Not calibrated",
    Flag.PHASE_CHANGE_RISK: "Fluid close to boiling",
    Flag.CREEP_DATA_CLAMPED: "Outside creep data",
    Flag.PLASTICITY_CORRECTION: "Plasticity correction applied",
}
METHOD: dict[Flag, str] = {
    Flag.FROM_FLAGGED_INPUT: "Input failed a quality check; last accepted value held (FR-7)",
    Flag.GAP_FILLED: "Gap in the data; inputs interpolated or held (FR-8)",
    Flag.UNKNOWN_INITIAL_STATE: "Steady state assumed at the first measurement (FR-20)",
    Flag.OUT_OF_ROM_RANGE: "Heat transfer outside the step-response library; nearest level used",
    Flag.OUT_OF_CALIBRATED_RANGE: "Inputs outside the valid range in calibration.yaml",
    Flag.UNCALIBRATED: "calibration.yaml version 0: heat transfer factors 1.0",
    Flag.PHASE_CHANGE_RISK: "Local fluid within 5 K of saturation (CoolProp)",
    Flag.CREEP_DATA_CLAMPED: "Creep rupture data extrapolated; value clamped (FR-27)",
    Flag.PLASTICITY_CORRECTION: "EN 13445-3 Clause 18 plasticity correction (k_e, k_nu)",
}


def combine(*parts: int) -> int:
    out = 0
    for p in parts:
        out |= int(p)
    return out


def is_valid(flags: int) -> bool:
    return (int(flags) & int(BLOCKING)) == 0


def names(flags: int) -> list[str]:
    return [f.name for f in Flag if f.name is not None and int(flags) & int(f)]


def reasons(flags: int) -> list[str]:
    return [REASON[f] for f in Flag if int(flags) & int(f)]
