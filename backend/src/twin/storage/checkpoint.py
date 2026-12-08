"""Model-state (de)serialisation for checkpoints (FR-32): msgpack plus raw NumPy buffers.

No pickle: only the dataclasses registered here can be rebuilt, so a tampered database
cannot make the service run code (spec 10).
"""

from __future__ import annotations

import dataclasses
from typing import Any

import msgpack
import numpy as np

from twin.damage.accumulate import DamageState, LocationDamageState
from twin.damage.rainflow import RainflowState
from twin.quality import QualityState
from twin.rom.convolution import InputWindow, LocationRomState, RomState
from twin.thermal.model import ThermalState

CHECKPOINT_VERSION = 2  # 2: transient 1D state and quality state (phase 2)


@dataclasses.dataclass(frozen=True)
class ModelState:
    """Everything the worker needs to continue exactly where it stopped."""

    last_ts_us: int
    quality: QualityState
    thermal: ThermalState
    rom: RomState
    damage: DamageState


_REGISTRY: dict[str, type[Any]] = {
    cls.__name__: cls
    for cls in (
        ModelState,
        QualityState,
        ThermalState,
        RomState,
        LocationRomState,
        InputWindow,
        DamageState,
        LocationDamageState,
        RainflowState,
    )
}


class CheckpointError(Exception):
    pass


def _encode(obj: Any) -> Any:
    if isinstance(obj, np.ndarray):
        arr = np.ascontiguousarray(obj)
        return {"__nd__": [arr.dtype.str, list(arr.shape), arr.tobytes()]}
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        name = type(obj).__name__
        if name not in _REGISTRY:
            raise CheckpointError(f"type {name} is not registered for checkpoints")
        return {
            "__dc__": name,
            "f": {f.name: _encode(getattr(obj, f.name)) for f in dataclasses.fields(obj)},
        }
    if isinstance(obj, tuple):
        return {"__tuple__": [_encode(x) for x in obj]}
    if isinstance(obj, list):
        return [_encode(x) for x in obj]
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    raise CheckpointError(f"cannot store {type(obj).__name__} in a checkpoint")


_ALLOWED_DTYPES = {"<f8", "<i8", "|b1"}


def _decode(obj: Any) -> Any:
    if isinstance(obj, dict):
        if "__nd__" in obj:
            dtype, shape, data = obj["__nd__"]
            if dtype not in _ALLOWED_DTYPES:
                raise CheckpointError(f"dtype {dtype} not allowed in a checkpoint")
            return np.frombuffer(data, dtype=np.dtype(dtype)).reshape(shape).copy()
        if "__dc__" in obj:
            cls = _REGISTRY.get(obj["__dc__"])
            if cls is None:
                raise CheckpointError(f"unknown type {obj['__dc__']} in checkpoint")
            return cls(**{k: _decode(v) for k, v in obj["f"].items()})
        if "__tuple__" in obj:
            return tuple(_decode(x) for x in obj["__tuple__"])
        raise CheckpointError("unexpected mapping in checkpoint")
    if isinstance(obj, list):
        return [_decode(x) for x in obj]
    return obj


def dumps(state: ModelState) -> bytes:
    packed = msgpack.packb(
        {"version": CHECKPOINT_VERSION, "state": _encode(state)}, use_bin_type=True
    )
    assert isinstance(packed, bytes)
    return packed


def loads(blob: bytes) -> ModelState:
    doc = msgpack.unpackb(blob, raw=False, strict_map_key=True)
    version = doc.get("version")
    if version != CHECKPOINT_VERSION:
        raise CheckpointError(
            f"checkpoint format {version} is not {CHECKPOINT_VERSION}; "
            "start a new run (`twin new-run`) or use the matching software version"
        )
    state = _decode(doc["state"])
    if not isinstance(state, ModelState):
        raise CheckpointError("checkpoint does not hold a model state")
    return state
