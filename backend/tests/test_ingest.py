from __future__ import annotations

import json

from fastapi.testclient import TestClient

from tests.helpers import measurement
from twin.storage import repo


def post(client: TestClient, body: object, **kw: object):  # type: ignore[no-untyped-def]
    return client.post("/api/measurements", json=body, **kw)


def test_single_and_batch(client: TestClient) -> None:
    r = post(client, measurement(0))
    assert r.status_code == 202
    assert r.json() == {"accepted": 1, "duplicates": 0, "last_timestamp": "2026-12-08T10:00:00Z"}
    r = post(client, {"measurements": [measurement(k) for k in range(1, 4)]})
    assert r.status_code == 202
    assert r.json()["accepted"] == 3
    assert r.json()["last_timestamp"] == "2026-12-08T10:00:03Z"


def test_time_zone_converted_to_utc(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    m = measurement(0)
    m["timestamp"] = "2026-12-08T11:00:00+01:00"
    assert post(client, m).json()["last_timestamp"] == "2026-12-08T10:00:00Z"


def test_batch_over_limit_413(client: TestClient) -> None:
    r = post(client, {"measurements": [measurement(k) for k in range(3601)]})
    assert r.status_code == 413
    assert r.headers["content-type"] == "application/problem+json"


def test_body_over_2mb_413(client: TestClient) -> None:
    body = json.dumps({"measurements": [measurement(0)], "pad": "x" * (2 * 1024 * 1024)})
    r = client.post("/api/measurements", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_naive_timestamp_422(client: TestClient) -> None:
    m = measurement(0)
    m["timestamp"] = "2026-12-08T10:00:00"
    r = post(client, m)
    assert r.status_code == 422
    assert "timestamp" in r.json()["detail"]


def test_nan_and_inf_422(client: TestClient) -> None:
    for bad in ("NaN", "Infinity", "-Infinity"):
        body = json.dumps(measurement(0)).replace("180.0", bad)
        r = client.post(
            "/api/measurements", content=body, headers={"content-type": "application/json"}
        )
        assert r.status_code == 422, bad


def test_missing_field_and_wrong_type_422(client: TestClient) -> None:
    m = measurement(0)
    del m["tube"]["flow_kg_s"]
    assert post(client, m).status_code == 422
    m = measurement(0)
    m["tube"]["flow_kg_s"] = "fast"
    assert post(client, m).status_code == 422
    m = measurement(0)
    m["extra"] = 1
    assert post(client, m).status_code == 422


def test_out_of_order_409(client: TestClient) -> None:
    post(client, measurement(10))
    r = post(client, measurement(5))
    assert r.status_code == 409
    assert r.json()["last_timestamp"] == "2026-12-08T10:00:10Z"


def test_batch_not_ascending_422(client: TestClient) -> None:
    r = post(client, {"measurements": [measurement(2), measurement(1)]})
    assert r.status_code == 422


def test_duplicate_counted(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    post(client, {"measurements": [measurement(k) for k in range(5)]})
    # a buffering client resends an overlapping batch after an outage
    r = post(client, {"measurements": [measurement(k) for k in range(3, 8)]})
    assert r.status_code == 202
    assert r.json() == {"accepted": 3, "duplicates": 2, "last_timestamp": "2026-12-08T10:00:07Z"}
    with services.engine.connect() as conn:
        assert repo.measurement_count(conn) == 8


def test_same_timestamp_different_payload_409(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    post(client, measurement(0))
    r = post(client, measurement(0, tube_t=181.0))
    assert r.status_code == 409
    with services.engine.connect() as conn:
        assert repo.measurement_count(conn) == 1


def test_conflict_rejects_whole_batch(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    post(client, measurement(10))
    r = post(client, {"measurements": [measurement(11), measurement(12)] + [measurement(3)]})
    assert r.status_code == 422  # not ascending
    r = post(client, {"measurements": [measurement(0, tube_t=1.0), measurement(11)]})
    assert r.status_code == 409
    with services.engine.connect() as conn:
        assert repo.measurement_count(conn) == 1


def test_implausible_value_stored_not_rejected(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    r = post(client, measurement(0, tube_t=-500.0, tube_flow=-3.0))
    assert r.status_code == 202
    with services.engine.connect() as conn:
        rows = repo.measurements_after(conn, None, 10)
    assert rows[0]["tube_temperature_c"] == -500.0


def test_durable_before_202(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    """The row is committed when 202 is returned: a fresh connection sees it."""
    post(client, measurement(0))
    with services.engine.connect() as conn:
        assert repo.last_measurement_ts(conn) is not None
