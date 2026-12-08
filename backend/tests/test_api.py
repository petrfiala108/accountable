from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import measurement, transient


def test_state_before_data(client: TestClient) -> None:
    s = client.get("/api/state").json()
    assert s["measurement_count"] == 0
    assert s["method"] == "linear_sum_mvp_approximation"
    assert s["exchanger"]["example"] is True
    assert s["safety_notice"].startswith("Not validated")
    assert [loc["timestamp"] for loc in s["locations"]] == [None] * 4


def test_state_after_processing(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    client.post("/api/measurements", json={"measurements": transient(120)})
    services.worker.process_available()
    s = client.get("/api/state").json()
    assert s["measurement_count"] == 120
    assert s["worker"]["lag_s"] == 0.0
    for loc in s["locations"]:
        assert loc["timestamp"] == "2026-12-08T10:01:59Z"
        assert loc["sigma_eq_mpa"] > 0
        assert "UNCALIBRATED" in loc["flag_names"]
        assert "Not calibrated" in loc["reasons"]
        assert loc["valid"] is False


def test_results_range_from_inclusive_to_exclusive(client: TestClient, services) -> None:  # type: ignore[no-untyped-def]
    client.post("/api/measurements", json={"measurements": [measurement(k) for k in range(10)]})
    services.worker.process_available()
    r = client.get(
        "/api/results",
        params={
            "location": "shell_body",
            "from": "2026-12-08T10:00:02Z",
            "to": "2026-12-08T10:00:05Z",
        },
    )
    assert r.status_code == 200
    ts = [p["timestamp"] for p in r.json()["points"]]
    assert ts == ["2026-12-08T10:00:02Z", "2026-12-08T10:00:03Z", "2026-12-08T10:00:04Z"]


def test_results_unknown_location_404(client: TestClient) -> None:
    r = client.get("/api/results", params={"location": "nope"})
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/problem+json"


def test_locations(client: TestClient) -> None:
    locs = client.get("/api/locations").json()
    assert [loc["id"] for loc in locs] == [
        "tubesheet_shell",
        "tube_tubesheet",
        "shell_inlet_nozzle",
        "shell_body",
    ]


def test_openapi_has_request_models(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert "MeasurementIn" in schema["components"]["schemas"]
    assert "StateOut" in schema["components"]["schemas"]
