from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from tests.helpers import measurement
from twin.api.app import create_app
from twin.api.services import StartupError
from twin.bootstrap import build_services


def test_non_local_bind_without_token_refuses(settings) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(StartupError, match="TWIN_INGEST_TOKEN"):
        build_services(dataclasses.replace(settings, host="0.0.0.0"))  # noqa: S104


def test_local_bind_without_token_starts(settings) -> None:  # type: ignore[no-untyped-def]
    build_services(settings).engine.dispose()


def test_token_required_on_post(settings) -> None:  # type: ignore[no-untyped-def]
    svc = build_services(dataclasses.replace(settings, host="0.0.0.0", ingest_token="s3cret"))  # noqa: S104
    with TestClient(create_app(svc, start_worker=False)) as c:
        assert c.post("/api/measurements", json=measurement(0)).status_code == 401
        r = c.post(
            "/api/measurements", json=measurement(0), headers={"Authorization": "Bearer nope"}
        )
        assert r.status_code == 401
        assert r.headers["content-type"] == "application/problem+json"
        r = c.post(
            "/api/measurements", json=measurement(0), headers={"Authorization": "Bearer s3cret"}
        )
        assert r.status_code == 202
        assert c.get("/api/health").status_code == 200  # reads stay open
    svc.engine.dispose()


def test_no_stack_trace_in_500(services, client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def boom(*_a, **_k):  # type: ignore[no-untyped-def]
        raise RuntimeError("secret internals /path/to/file.py line 12")

    monkeypatch.setattr(services.ingestor, "ingest", boom)
    r = client.post("/api/measurements", json=measurement(0))
    assert r.status_code == 500
    assert r.headers["content-type"] == "application/problem+json"
    assert "secret" not in r.text and "Traceback" not in r.text and ".py" not in r.text
