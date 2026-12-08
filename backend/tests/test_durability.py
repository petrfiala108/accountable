"""NFR-3 / NFR-5: kill the worker at random points, restart, compare bit for bit."""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from sqlalchemy import select

from tests.helpers import EXCHANGER_DIR, transient
from twin.api.services import Settings
from twin.bootstrap import build_services
from twin.ingest import MeasurementIn
from twin.storage import schema as s

N = 400
CHILD = Path(__file__).with_name("durability_child.py")


def ingest(db: Path, rom_root: Path) -> None:
    svc = build_services(Settings(db_path=db, exchanger_dir=EXCHANGER_DIR, rom_root=rom_root))
    svc.ingestor.ingest([MeasurementIn.model_validate(m) for m in transient(N, seed=7)])
    svc.engine.dispose()


def finish(db: Path, rom_root: Path) -> None:
    svc = build_services(Settings(db_path=db, exchanger_dir=EXCHANGER_DIR, rom_root=rom_root))
    svc.worker.load()
    svc.worker.process_available()
    svc.engine.dispose()


def dump(db: Path, rom_root: Path) -> dict[str, list[str]]:
    svc = build_services(Settings(db_path=db, exchanger_dir=EXCHANGER_DIR, rom_root=rom_root))
    out = {}
    with svc.engine.connect() as conn:
        for t in (s.result, s.cycle, s.damage):
            pk = list(t.primary_key.columns)
            out[t.name] = [repr(tuple(r)) for r in conn.execute(select(t).order_by(*pk))]
        out["processed"] = [
            repr(tuple(r))
            for r in conn.execute(
                select(s.measurement.c.ts_us, s.measurement.c.processed).order_by(
                    s.measurement.c.ts_us
                )
            )
        ]
    svc.engine.dispose()
    return out


def test_kill_and_restart_identical(tmp_path: Path, rom_root: Path) -> None:
    ref_db = tmp_path / "ref.sqlite"
    ingest(ref_db, rom_root)
    finish(ref_db, rom_root)
    reference = dump(ref_db, rom_root)
    assert len(reference["result"]) == 4 * N
    assert reference["cycle"], "the transient should close some cycles"

    rng = np.random.default_rng(2026)
    kills = [int(rng.integers(1, N)) for _ in range(20)]
    dbs = [tmp_path / f"run{seed}.sqlite" for seed in range(len(kills))]
    for db in dbs:
        ingest(db, rom_root)

    def kill(args: tuple[Path, int]) -> subprocess.CompletedProcess[str]:
        db, kill_after = args
        return subprocess.run(  # noqa: S603
            [
                sys.executable,
                str(CHILD),
                str(db),
                str(EXCHANGER_DIR),
                str(rom_root),
                str(kill_after),
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )

    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
        children = list(pool.map(kill, zip(dbs, kills, strict=True)))

    for seed, (db, kill_after, child) in enumerate(zip(dbs, kills, children, strict=True)):
        assert child.returncode == 9, child.stderr
        finish(db, rom_root)
        got = dump(db, rom_root)
        for table in reference:
            assert got[table] == reference[table], f"seed {seed}, kill after {kill_after}: {table}"
