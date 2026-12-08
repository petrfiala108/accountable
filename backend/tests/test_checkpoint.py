from __future__ import annotations

import dataclasses

import msgpack
import numpy as np
import pytest

from tests.helpers import transient
from twin.chain import Chain, row_to_measurement
from twin.storage import checkpoint as ck
from twin.storage import repo


def model_state(services, client):  # type: ignore[no-untyped-def]
    client.post("/api/measurements", json={"measurements": transient(200)})
    services.worker.process_available()
    return services.worker._state


def assert_equal_state(a, b) -> None:  # type: ignore[no-untyped-def]
    if dataclasses.is_dataclass(a):
        assert type(a) is type(b)
        for f in dataclasses.fields(a):
            assert_equal_state(getattr(a, f.name), getattr(b, f.name))
    elif isinstance(a, np.ndarray):
        assert a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()
    elif isinstance(a, tuple | list):
        assert len(a) == len(b)
        for x, y in zip(a, b, strict=True):
            assert_equal_state(x, y)
    else:
        assert a == b and type(a) is type(b)


def test_round_trip(services, client) -> None:  # type: ignore[no-untyped-def]
    state = model_state(services, client)
    assert_equal_state(ck.loads(ck.dumps(state)), state)


def test_round_trip_continues_identically(services, client) -> None:  # type: ignore[no-untyped-def]
    state = model_state(services, client)
    restored = ck.loads(ck.dumps(state))
    chain = Chain(services.config, services.library)
    client.post("/api/measurements", json={"measurements": transient(20, start_k=200)})
    with services.engine.connect() as conn:
        rows = repo.measurements_after(conn, state.last_ts_us, 100)
    a, b = state, restored
    for row in rows:
        a, out_a = chain.step(a, row_to_measurement(row))
        b, out_b = chain.step(b, row_to_measurement(row))
        for x, y in zip(out_a.stresses, out_b.stresses, strict=True):
            assert x.stress_pa.tobytes() == y.stress_pa.tobytes()


def test_other_version_refused(services, client) -> None:  # type: ignore[no-untyped-def]
    blob = ck.dumps(model_state(services, client))
    doc = msgpack.unpackb(blob, raw=False)
    doc["version"] = 999
    with pytest.raises(ck.CheckpointError, match="999"):
        ck.loads(msgpack.packb(doc, use_bin_type=True))


def test_no_pickle_and_unknown_types_refused(services, client) -> None:  # type: ignore[no-untyped-def]
    blob = ck.dumps(model_state(services, client))
    assert not blob.startswith(b"\x80")  # pickle protocol marker
    assert b"numpy.core" not in blob and b"builtins" not in blob
    evil = msgpack.packb(
        {"version": ck.CHECKPOINT_VERSION, "state": {"__dc__": "Popen", "f": {}}}, use_bin_type=True
    )
    with pytest.raises(ck.CheckpointError, match="unknown type"):
        ck.loads(evil)
    evil = msgpack.packb(
        {"version": ck.CHECKPOINT_VERSION, "state": {"__nd__": ["|O", [1], b"\x00" * 8]}},
        use_bin_type=True,
    )
    with pytest.raises(ck.CheckpointError, match="dtype"):
        ck.loads(evil)
