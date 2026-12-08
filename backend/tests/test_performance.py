"""NFR-1 with the synthetic ROM: a 1-hour transient at 1 s through the real worker and
database. p95 per measurement <= 50 ms; replay at least 20x real time."""

from __future__ import annotations

import time

import numpy as np
from fastapi.testclient import TestClient

from tests.helpers import transient

HOUR_S = 3600


def test_one_hour_transient(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    r = client.post("/api/measurements", json={"measurements": transient(HOUR_S, seed=7)})
    assert r.status_code == 202
    assert r.json()["accepted"] == HOUR_S

    t0 = time.perf_counter()
    assert services.worker.process_available() == HOUR_S
    wall_s = time.perf_counter() - t0

    timings = np.asarray(services.worker.status.timings_ms)
    p95 = float(np.percentile(timings, 95))
    print(
        f"chain p50 {np.percentile(timings, 50):.1f} ms, p95 {p95:.1f} ms; "
        f"replay {HOUR_S / wall_s:.0f}x real time"
    )
    assert p95 <= 50.0
    assert HOUR_S / wall_s >= 20.0
