"""Database reads and writes. Bound parameters only (spec 10)."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Table, func, select, update
from sqlalchemy.dialects.sqlite import insert

from twin.storage import schema as s


def ts_to_iso(ts_us: int) -> str:
    return (
        datetime.fromtimestamp(ts_us // 1_000_000, tz=UTC)
        .replace(microsecond=ts_us % 1_000_000)
        .isoformat()
        .replace("+00:00", "Z")
    )


def dt_to_us(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("timestamp has no time zone")
    delta = dt.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def upsert(conn: Connection, table: Table, rows: Sequence[dict[str, Any]]) -> None:
    if not rows:
        return
    pk = [c.name for c in table.primary_key.columns]
    stmt = insert(table)
    stmt = stmt.on_conflict_do_update(
        index_elements=pk,
        set_={c.name: stmt.excluded[c.name] for c in table.columns if c.name not in pk},
    )
    conn.execute(stmt, list(rows))


# --- meta and run -------------------------------------------------------------------------


def get_meta(conn: Connection, key: str) -> str | None:
    return conn.execute(select(s.meta.c.value).where(s.meta.c.key == key)).scalar_one_or_none()


def set_meta(conn: Connection, key: str, value: str) -> None:
    upsert(conn, s.meta, [{"key": key, "value": value}])


def current_run(conn: Connection) -> dict[str, Any] | None:
    row = conn.execute(select(s.run).order_by(s.run.c.id.desc()).limit(1)).mappings().first()
    return dict(row) if row else None


# --- measurements -------------------------------------------------------------------------


def last_measurement_ts(conn: Connection) -> int | None:
    return conn.execute(select(func.max(s.measurement.c.ts_us))).scalar_one_or_none()


def measurement_hashes(conn: Connection, ts: Iterable[int]) -> dict[int, str]:
    ts = list(ts)
    out: dict[int, str] = {}
    for i in range(0, len(ts), 500):
        chunk = ts[i : i + 500]
        rows = conn.execute(
            select(s.measurement.c.ts_us, s.measurement.c.payload_hash).where(
                s.measurement.c.ts_us.in_(chunk)
            )
        )
        out.update({r.ts_us: r.payload_hash for r in rows})
    return out


def measurements_after(
    conn: Connection, after_ts_us: int | None, limit: int
) -> list[dict[str, Any]]:
    q = select(s.measurement).order_by(s.measurement.c.ts_us).limit(limit)
    if after_ts_us is not None:
        q = q.where(s.measurement.c.ts_us > after_ts_us)
    return [dict(r) for r in conn.execute(q).mappings()]


def mark_processed(conn: Connection, ts_flags: Sequence[tuple[int, int]]) -> None:
    for ts, flags in ts_flags:
        conn.execute(
            update(s.measurement)
            .where(s.measurement.c.ts_us == ts)
            .values(processed=True, quality_flags=flags)
        )


def last_processed_ts(conn: Connection) -> int | None:
    return conn.execute(
        select(func.max(s.measurement.c.ts_us)).where(s.measurement.c.processed.is_(True))
    ).scalar_one_or_none()


def measurement_count(conn: Connection) -> int:
    return int(conn.execute(select(func.count()).select_from(s.measurement)).scalar_one())


# --- checkpoints --------------------------------------------------------------------------


def save_checkpoint(conn: Connection, ts_us: int, blob: bytes, schema_version: int) -> None:
    upsert(conn, s.checkpoint, [{"ts_us": ts_us, "schema_version": schema_version, "state": blob}])
    # Keep the last few only; older ones are never used.
    old = (
        conn.execute(select(s.checkpoint.c.ts_us).order_by(s.checkpoint.c.ts_us.desc()).offset(3))
        .scalars()
        .all()
    )
    if old:
        conn.execute(s.checkpoint.delete().where(s.checkpoint.c.ts_us.in_(old)))


def latest_checkpoint(conn: Connection) -> tuple[int, int, bytes] | None:
    row = conn.execute(select(s.checkpoint).order_by(s.checkpoint.c.ts_us.desc()).limit(1)).first()
    return (row.ts_us, row.schema_version, row.state) if row else None


# --- results ------------------------------------------------------------------------------


def _clean(v: Any) -> Any:
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def range_query(
    conn: Connection,
    table: Table,
    ts_col: str,
    from_us: int | None,
    to_us: int | None,
    location: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    col = table.c[ts_col]
    q = select(table).order_by(col)
    if location is not None:
        q = q.where(table.c.location == location)
    if from_us is not None:
        q = q.where(col >= from_us)
    if to_us is not None:
        q = q.where(col < to_us)
    if limit is not None:
        q = q.limit(limit)
    return [{k: _clean(v) for k, v in r.items()} for r in conn.execute(q).mappings()]


def latest_result(conn: Connection, location: str) -> dict[str, Any] | None:
    row = (
        conn.execute(
            select(s.result)
            .where(s.result.c.location == location)
            .order_by(s.result.c.ts_us.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def latest_damage(conn: Connection, location: str) -> dict[str, Any] | None:
    row = (
        conn.execute(
            select(s.damage)
            .where(s.damage.c.location == location)
            .order_by(s.damage.c.ts_us.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None
