from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.helpers import EXCHANGER_DIR
from twin.config import ConfigError, load_config


def copy_exchanger(tmp_path: Path) -> Path:
    d = tmp_path / "exchanger"
    shutil.copytree(EXCHANGER_DIR, d)
    return d


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_example_loads() -> None:
    cfg = load_config(EXCHANGER_DIR)
    assert cfg.geometry.example is True
    assert len(cfg.geometry.locations) == 4
    assert cfg.calibration.version == 0
    assert len(cfg.rom_key) == 64


def test_unknown_key_rejected(tmp_path: Path) -> None:
    d = copy_exchanger(tmp_path)
    edit(d / "geometry.yaml", "example: true", "example: true\ncolour: blue")
    with pytest.raises(ConfigError, match="colour"):
        load_config(d)


def test_missing_unit_field_rejected(tmp_path: Path) -> None:
    d = copy_exchanger(tmp_path)
    edit(d / "geometry.yaml", "  thickness_mm: 80.0\n", "  thickness: 80.0\n")
    with pytest.raises(ConfigError, match="thickness"):
        load_config(d)


def test_bad_type_rejected(tmp_path: Path) -> None:
    d = copy_exchanger(tmp_path)
    edit(d / "geometry.yaml", "count: 400", "count: many")
    with pytest.raises(ConfigError, match="count"):
        load_config(d)


def test_unknown_grade_rejected(tmp_path: Path) -> None:
    d = copy_exchanger(tmp_path)
    edit(d / "geometry.yaml", "tubesheet: P355GH", "tubesheet: X99")
    with pytest.raises(ConfigError, match="X99"):
        load_config(d)


def test_rom_key_stable_and_sensitive(tmp_path: Path) -> None:
    d = copy_exchanger(tmp_path)
    k1 = load_config(d).rom_key
    assert load_config(d).rom_key == k1
    # CRLF checkout gives the same key
    p = d / "materials.yaml"
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert load_config(d).rom_key == k1
    edit(d / "geometry.yaml", "thickness_mm: 80.0", "thickness_mm: 81.0")
    assert load_config(d).rom_key != k1


def test_calibration_changes_run_fingerprint_not_rom_key(tmp_path: Path) -> None:
    d = copy_exchanger(tmp_path)
    c1 = load_config(d)
    edit(d / "calibration.yaml", "bundle: 1.0", "bundle: 1.1")
    c2 = load_config(d)
    assert c1.rom_key == c2.rom_key
    assert c1.run_fingerprint(b"{}") != c2.run_fingerprint(b"{}")
    assert c1.run_fingerprint(b"{}") != c1.run_fingerprint(b'{"x":1}')
    assert c1.run_fingerprint(b"{}") == c1.run_fingerprint(b"{}")
