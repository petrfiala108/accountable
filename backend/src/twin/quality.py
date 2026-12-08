"""Data quality checks (FR-6..8). Phase 1: pass-through; every measurement is accepted."""

from __future__ import annotations

from dataclasses import dataclass

from twin.model_types import Measurement, ModelInput


@dataclass(frozen=True)
class QualityState:
    last_ts_us: int | None = None


@dataclass(frozen=True)
class QualityOutcome:
    signal_flags: int  # bit set stored on the measurement row
    blocking: bool  # True -> no damage for this step (FR-7)
    gap_filled: bool
    not_assessed_s: float  # time added to "time not assessed" (C7)


def initial_state() -> QualityState:
    return QualityState()


def check(
    meas: Measurement, q_state: QualityState
) -> tuple[QualityOutcome, ModelInput, QualityState]:
    outcome = QualityOutcome(signal_flags=0, blocking=False, gap_filled=False, not_assessed_s=0.0)
    model_input = ModelInput(ts_us=meas.ts_us, tube=meas.tube, shell=meas.shell)
    return outcome, model_input, QualityState(last_ts_us=meas.ts_us)
