"""SQLite tables (spec 7.1), SQLAlchemy Core, WAL mode.

Timestamps are stored as integer microseconds since the Unix epoch, UTC (column ``ts_us``).
Quantities are stored in engineering units with the unit in the column name (spec 7.2).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    Engine,
    Float,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    create_engine,
    event,
)

SCHEMA_VERSION = 1

metadata = MetaData()

SIGNAL_COLUMNS = (
    "tube_flow_kg_s",
    "tube_pressure_bar_g",
    "tube_temperature_c",
    "shell_flow_kg_s",
    "shell_pressure_bar_g",
    "shell_temperature_c",
)
OUTLET_COLUMNS = (
    "tube_outlet_temperature_c",
    "tube_outlet_pressure_bar_g",
    "shell_outlet_temperature_c",
    "shell_outlet_pressure_bar_g",
)
STRESS_COLUMNS = ("sxx_mpa", "syy_mpa", "szz_mpa", "sxy_mpa", "syz_mpa", "sxz_mpa")
RESULT_VALUE_COLUMNS = (
    "tube_temperature_c",
    "tube_htc_w_m2k",
    "shell_temperature_c",
    "shell_htc_w_m2k",
    "metal_temperature_c",
    *STRESS_COLUMNS,
    "sigma_eq_mpa",
    "sigma_n_mpa",
    "utilisation",
)
RESULT_AGG_COLUMNS = (
    "metal_temperature_c",
    "tube_temperature_c",
    "shell_temperature_c",
    "sigma_eq_mpa",
    "sigma_n_mpa",
    "utilisation",
)

run = Table(
    "run",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("fingerprint", String, nullable=False),
    Column("rom_key", String, nullable=False),
    Column("created", String, nullable=False),
    Column("software_version", String, nullable=False),
    Column("initial_state_mode", String, nullable=False),
    Column("notes", String, nullable=True),
)

measurement = Table(
    "measurement",
    metadata,
    Column("ts_us", Integer, primary_key=True, autoincrement=False),
    *(Column(c, Float, nullable=False) for c in SIGNAL_COLUMNS),
    *(Column(c, Float, nullable=True) for c in OUTLET_COLUMNS),
    Column("payload_hash", String, nullable=False),
    Column("quality_flags", Integer, nullable=False, default=0),
    Column("processed", Boolean, nullable=False, default=False),
)
Index("ix_measurement_processed", measurement.c.processed, measurement.c.ts_us)

result = Table(
    "result",
    metadata,
    Column("location", String, primary_key=True),
    Column("ts_us", Integer, primary_key=True, autoincrement=False),
    *(Column(c, Float, nullable=False) for c in RESULT_VALUE_COLUMNS),
    Column("flags", Integer, nullable=False),
)
Index("ix_result_ts", result.c.ts_us)

cycle = Table(
    "cycle",
    metadata,
    Column("location", String, primary_key=True),
    Column("ts_a_us", Integer, primary_key=True, autoincrement=False),
    Column("ts_b_us", Integer, primary_key=True, autoincrement=False),
    Column("closed_ts_us", Integer, nullable=False),
    Column("range_mpa", Float, nullable=False),
    Column("corrected_range_mpa", Float, nullable=False),
    Column("mean_metal_temperature_c", Float, nullable=False),
    Column("count", Float, nullable=False),
    Column("allowed_cycles", Float, nullable=True),  # NULL = infinite
    Column("damage", Float, nullable=False),
    Column("plasticity", Boolean, nullable=False),
)
Index("ix_cycle_closed", cycle.c.location, cycle.c.closed_ts_us)

damage = Table(
    "damage",
    metadata,
    Column("location", String, primary_key=True),
    Column("ts_us", Integer, primary_key=True, autoincrement=False),
    Column("fatigue", Float, nullable=False),
    Column("creep", Float, nullable=False),
    Column("total", Float, nullable=False),
    Column("time_not_assessed_s", Float, nullable=False),
    Column("residue_estimate", Float, nullable=False),
)


def _result_agg(name: str) -> Table:
    cols: list[Any] = [
        Column("location", String, primary_key=True),
        Column("bucket_us", Integer, primary_key=True, autoincrement=False),
        Column("count", Integer, nullable=False),
        Column("flags_or", Integer, nullable=False),
        Column("damage_total", Float, nullable=True),
    ]
    for c in RESULT_AGG_COLUMNS:
        cols += [Column(f"{c}_min", Float), Column(f"{c}_max", Float), Column(f"{c}_mean", Float)]
    return Table(name, metadata, *cols)


def _measurement_agg(name: str) -> Table:
    cols: list[Any] = [
        Column("bucket_us", Integer, primary_key=True, autoincrement=False),
        Column("count", Integer, nullable=False),
        Column("flagged_count", Integer, nullable=False),
    ]
    for c in SIGNAL_COLUMNS:
        cols += [Column(f"{c}_min", Float), Column(f"{c}_max", Float), Column(f"{c}_mean", Float)]
    return Table(name, metadata, *cols)


result_1m = _result_agg("result_1m")
result_1h = _result_agg("result_1h")
measurement_1m = _measurement_agg("measurement_1m")
measurement_1h = _measurement_agg("measurement_1h")

checkpoint = Table(
    "checkpoint",
    metadata,
    Column("ts_us", Integer, primary_key=True, autoincrement=False),
    Column("schema_version", Integer, nullable=False),
    Column("state", LargeBinary, nullable=False),
)

meta = Table(
    "meta",
    metadata,
    Column("key", String, primary_key=True),
    Column("value", String, nullable=False),
)


def make_engine(path: Path) -> Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path.as_posix()}", future=True)

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        # FULL: an acknowledged (202) measurement survives a power cut (NFR-3).
        cur.execute("PRAGMA synchronous=FULL")
        cur.execute("PRAGMA busy_timeout=10000")
        cur.close()

    metadata.create_all(engine)
    return engine
