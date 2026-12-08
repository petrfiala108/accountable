"""The single ordered processing loop (spec 5.3).

Reads stored measurements after the last processed one, runs the chain, and writes results,
cycles, damage and (when due) a checkpoint in one transaction per batch. On start it loads
the last checkpoint and reprocesses everything after it; writes are upserts, so reprocessing
gives identical rows (FR-32, NFR-3).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine

from twin.chain import Chain, cycle_rows, damage_rows, result_rows, row_to_measurement
from twin.storage import checkpoint as ckpt
from twin.storage import repo
from twin.storage import schema as s
from twin.validity import is_valid, names, reasons

log = logging.getLogger("twin.worker")

BATCH_SIZE = 100
CHECKPOINT_INTERVAL_US = 60_000_000  # data time between checkpoints (FR-32)
UPDATE_MIN_INTERVAL_S = 1.0  # at most one SSE update per second (FR-35)

Publish = Callable[[str, dict[str, Any]], None]


@dataclass
class WorkerStatus:
    state: str = "starting"  # starting | running | idle | error | stopped
    last_processed_ts_us: int | None = None
    last_received_ts_us: int | None = None
    error: str | None = None
    processed_count: int = 0
    timings_ms: list[float] = field(default_factory=list)

    @property
    def lag_s(self) -> float | None:
        """Newest received minus newest processed timestamp; None before anything is processed."""
        if self.last_received_ts_us is None:
            return 0.0
        if self.last_processed_ts_us is None:
            return None
        return max(0.0, (self.last_received_ts_us - self.last_processed_ts_us) / 1e6)


class Worker:
    def __init__(self, engine: Engine, chain: Chain, publish: Publish | None = None):
        self.engine = engine
        self.chain = chain
        self.publish = publish or (lambda _e, _d: None)
        self.status = WorkerStatus()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: ckpt.ModelState | None = None
        self._last_checkpoint_us: int | None = None
        self._last_update_wall = 0.0
        self._pending_update: dict[str, Any] | None = None

    # --- lifecycle ----------------------------------------------------------------------

    def load(self) -> None:
        with self.engine.connect() as conn:
            found = repo.latest_checkpoint(conn)
            self.status.last_received_ts_us = repo.last_measurement_ts(conn)
        if found is not None:
            ts, version, blob = found
            if version != s.SCHEMA_VERSION:
                raise ckpt.CheckpointError(
                    f"checkpoint schema {version} is not {s.SCHEMA_VERSION}; start a new run"
                )
            self._state = ckpt.loads(blob)
            self._last_checkpoint_us = ts
            self.status.last_processed_ts_us = self._state.last_ts_us

    def start(self) -> None:
        self.load()
        self._thread = threading.Thread(target=self._run, name="twin-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 30.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if self._state is not None:
            with self.engine.begin() as conn:
                self._write_checkpoint(conn)
        self.status.state = "stopped"

    def wake(self, last_received_ts_us: int | None = None) -> None:
        if last_received_ts_us is not None:
            self.status.last_received_ts_us = last_received_ts_us
        self._wake.set()

    # --- processing ---------------------------------------------------------------------

    def _write_checkpoint(self, conn: Any) -> None:
        assert self._state is not None
        repo.save_checkpoint(
            conn, self._state.last_ts_us, ckpt.dumps(self._state), s.SCHEMA_VERSION
        )
        self._last_checkpoint_us = self._state.last_ts_us

    def process_available(self, max_batches: int | None = None) -> int:
        """Process stored measurements until none are left. Returns how many were processed."""
        total = 0
        batches = 0
        while not self._stop.is_set():
            n = self.process_batch()
            total += n
            batches += 1
            if n == 0 or (max_batches is not None and batches >= max_batches):
                break
        return total

    def process_batch(self) -> int:
        after = self._state.last_ts_us if self._state is not None else None
        with self.engine.connect() as conn:
            rows = repo.measurements_after(conn, after, BATCH_SIZE)
        if not rows:
            return 0
        results: list[dict[str, Any]] = []
        cycles: list[dict[str, Any]] = []
        damage: list[dict[str, Any]] = []
        processed: list[tuple[int, int]] = []
        state = self._state
        last_out = None
        for row in rows:
            t0 = time.perf_counter()
            state, out = self.chain.step(state, row_to_measurement(row))
            self._record_timing((time.perf_counter() - t0) * 1000.0)
            results += result_rows(out)
            cycles += cycle_rows(out)
            damage += damage_rows(out)
            processed.append((out.ts_us, out.quality_flags))
            last_out = out
        assert state is not None and last_out is not None
        with self.engine.begin() as conn:
            repo.upsert(conn, s.result, results)
            repo.upsert(conn, s.cycle, cycles)
            repo.upsert(conn, s.damage, damage)
            repo.mark_processed(conn, processed)
            self._state = state
            if (
                self._last_checkpoint_us is None
                or state.last_ts_us - self._last_checkpoint_us >= CHECKPOINT_INTERVAL_US
            ):
                self._write_checkpoint(conn)
        self.status.last_processed_ts_us = state.last_ts_us
        if (
            self.status.last_received_ts_us is None
            or state.last_ts_us > self.status.last_received_ts_us
        ):
            self.status.last_received_ts_us = state.last_ts_us
        self.status.processed_count += len(rows)
        self._queue_update(last_out, results[-len(self.chain.location_ids) :])
        return len(rows)

    def _record_timing(self, ms: float) -> None:
        t = self.status.timings_ms
        t.append(ms)
        if len(t) > 3600:
            del t[: len(t) - 3600]

    def _queue_update(self, out: Any, rows: list[dict[str, Any]]) -> None:
        locations = []
        for row, d in zip(rows, out.damage, strict=True):
            locations.append(
                {
                    "id": row["location"],
                    "sigma_eq_mpa": row["sigma_eq_mpa"],
                    "metal_temperature_c": row["metal_temperature_c"],
                    "utilisation": row["utilisation"],
                    "fatigue": d.fatigue,
                    "creep": d.creep,
                    "damage_total": d.total,
                    "time_not_assessed_s": d.time_not_assessed_s,
                    "flags": row["flags"],
                    "flag_names": names(row["flags"]),
                    "reasons": reasons(row["flags"]),
                    "valid": is_valid(row["flags"]),
                }
            )
        self._pending_update = {"timestamp": repo.ts_to_iso(out.ts_us), "locations": locations}
        self._flush_update()

    def _flush_update(self, force: bool = False) -> None:
        now = time.monotonic()
        if self._pending_update is not None and (
            force or now - self._last_update_wall >= UPDATE_MIN_INTERVAL_S
        ):
            self.publish("update", self._pending_update)
            self._pending_update = None
            self._last_update_wall = now
            self.publish("status", self.status_payload())

    def status_payload(self) -> dict[str, Any]:
        st = self.status
        return {
            "worker": st.state,
            "lag_s": st.lag_s,
            "error": st.error,
            "last_processed": None
            if st.last_processed_ts_us is None
            else repo.ts_to_iso(st.last_processed_ts_us),
            "last_received": None
            if st.last_received_ts_us is None
            else repo.ts_to_iso(st.last_received_ts_us),
        }

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.status.state = "running"
                n = self.process_batch()
                if n == 0:
                    self.status.state = "idle"
                    self._flush_update()
                    self._wake.wait(0.25)
                    self._wake.clear()
            except Exception as exc:  # keep the service up; report in /api/state
                log.exception("processing failed")
                self.status.state = "error"
                self.status.error = f"{type(exc).__name__}: {exc}"
                self.publish("status", self.status_payload())
                self._stop.wait(5.0)
