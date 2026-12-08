"""Measurement ingestion: validation, ordering, duplicates, durable insert (FR-1..5)."""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from twin.storage import repo
from twin.storage import schema as s

MAX_BATCH = 3600
MAX_BODY_BYTES = 2 * 1024 * 1024

FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]


class SideIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow_kg_s: FiniteFloat
    pressure_bar_g: FiniteFloat
    temperature_c: FiniteFloat
    outlet_temperature_c: FiniteFloat | None = None
    outlet_pressure_bar_g: FiniteFloat | None = None


class MeasurementIn(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "timestamp": "2026-12-08T10:15:00+01:00",
                "tube": {"flow_kg_s": 12.0, "pressure_bar_g": 20.0, "temperature_c": 180.0},
                "shell": {"flow_kg_s": 30.0, "pressure_bar_g": 6.0, "temperature_c": 95.0},
            }
        },
    )

    timestamp: AwareDatetime = Field(description="ISO 8601 with a time zone; stored in UTC")
    tube: SideIn
    shell: SideIn


class BatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    measurements: list[MeasurementIn] = Field(description="ascending time order, at most 3,600")


class IngestOut(BaseModel):
    accepted: int
    duplicates: int
    last_timestamp: str | None


class OrderConflict(Exception):
    def __init__(self, detail: str, last_ts_us: int | None):
        super().__init__(detail)
        self.detail = detail
        self.last_ts_us = last_ts_us


class BatchOrderError(Exception):
    pass


@dataclass(frozen=True)
class IngestResult:
    accepted: int
    duplicates: int
    last_ts_us: int | None


def to_row(m: MeasurementIn) -> dict[str, object]:
    row: dict[str, object] = {"ts_us": repo.dt_to_us(m.timestamp)}
    for side_name in ("tube", "shell"):
        side: SideIn = getattr(m, side_name)
        row[f"{side_name}_flow_kg_s"] = side.flow_kg_s
        row[f"{side_name}_pressure_bar_g"] = side.pressure_bar_g
        row[f"{side_name}_temperature_c"] = side.temperature_c
        row[f"{side_name}_outlet_temperature_c"] = side.outlet_temperature_c
        row[f"{side_name}_outlet_pressure_bar_g"] = side.outlet_pressure_bar_g
    canonical = json.dumps(
        [row["ts_us"], *(row[c] for c in (*s.SIGNAL_COLUMNS, *s.OUTLET_COLUMNS))],
        separators=(",", ":"),
    )
    row["payload_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    row["quality_flags"] = 0
    row["processed"] = False
    return row


class Ingestor:
    """Serialises ingestion so the ordering check and the insert are atomic."""

    def __init__(self, engine: Engine):
        self.engine = engine
        self._lock = threading.Lock()

    def ingest(self, measurements: list[MeasurementIn]) -> IngestResult:
        rows = [to_row(m) for m in measurements]
        ts = [int(r["ts_us"]) for r in rows]  # type: ignore[call-overload]
        if any(b <= a for a, b in zip(ts, ts[1:], strict=False)):
            raise BatchOrderError(
                "Measurements in a batch must be in strictly ascending time order."
            )
        with self._lock, self.engine.begin() as conn:
            last = repo.last_measurement_ts(conn)
            old = [t for t in ts if last is not None and t <= last]
            stored = repo.measurement_hashes(conn, old) if old else {}
            new_rows = []
            duplicates = 0
            for r, t in zip(rows, ts, strict=True):
                if last is not None and t <= last:
                    h = stored.get(t)
                    if h is None:
                        raise OrderConflict(
                            f"Measurement at {repo.ts_to_iso(t)} is older than the last stored "
                            f"one ({repo.ts_to_iso(last)}). Send only newer measurements.",
                            last,
                        )
                    if h != r["payload_hash"]:
                        raise OrderConflict(
                            f"A different measurement is already stored at {repo.ts_to_iso(t)}.",
                            last,
                        )
                    duplicates += 1
                else:
                    new_rows.append(r)
            if new_rows:
                conn.execute(s.measurement.insert(), new_rows)
            new_last = max(ts[-1], last) if last is not None else ts[-1]
        return IngestResult(accepted=len(new_rows), duplicates=duplicates, last_ts_us=new_last)
