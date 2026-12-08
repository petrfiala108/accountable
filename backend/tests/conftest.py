from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.helpers import EXCHANGER_DIR, REPO_ROOT
from twin.api.app import create_app
from twin.api.services import Services, Settings
from twin.bootstrap import build_services


@pytest.fixture(scope="session")
def rom_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The synthetic library for the example exchanger, written by the real precompute CLI."""
    root = tmp_path_factory.mktemp("rom")
    uv = shutil.which("uv")
    assert uv, "uv is needed to run the precompute"
    subprocess.run(  # noqa: S603
        [
            uv,
            "run",
            "--project",
            str(REPO_ROOT / "precompute"),
            "precompute",
            "synthetic",
            "--exchanger",
            str(EXCHANGER_DIR),
            "--rom-root",
            str(root),
        ],
        check=True,
        capture_output=True,
    )
    return root


@pytest.fixture
def settings(tmp_path: Path, rom_root: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "twin.sqlite", exchanger_dir=EXCHANGER_DIR, rom_root=rom_root
    )


@pytest.fixture
def services(settings: Settings) -> Iterator[Services]:
    svc = build_services(settings)
    yield svc
    svc.engine.dispose()


@pytest.fixture
def client(services: Services) -> Iterator[TestClient]:
    with TestClient(create_app(services, start_worker=False), raise_server_exceptions=False) as c:
        yield c
