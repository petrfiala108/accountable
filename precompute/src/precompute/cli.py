"""`precompute` command line: synthetic, check-tools (phase 1); build, direct, sensitivity
follow in phase 3."""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess  # noqa: S404 - only fixed argument lists, no shell
import sys
from pathlib import Path

from twin.config import ConfigError, load_config

REPO_ROOT = Path(__file__).resolve().parents[3]


def _ccx_path() -> str | None:
    for name in ("ccx", "ccx.exe", "ccx_static", "ccx_2.22", "ccx_2.21"):
        found = shutil.which(name)
        if found:
            return found
    return None


def check_tools(_args: argparse.Namespace) -> int:
    ok = True
    print(f"Python      {platform.python_version()} ({sys.executable})")
    try:
        import cadquery

        print(f"CadQuery    {cadquery.__version__}")
    except Exception as exc:  # report every failure, do not stop at the first
        ok = False
        print(f"CadQuery    MISSING ({exc})")
    try:
        import gmsh

        gmsh.initialize()
        print(f"gmsh        {gmsh.option.getString('General.Version')}")
        gmsh.finalize()
    except Exception as exc:
        ok = False
        print(f"gmsh        MISSING ({exc})")
    ccx = _ccx_path()
    if ccx is None:
        ok = False
        print("CalculiX    MISSING: put ccx (or ccx.exe) on PATH; see docs/STATUS.md")
    else:
        try:
            run = subprocess.run([ccx, "-v"], capture_output=True, text=True, timeout=30)  # noqa: S603
            text = (run.stdout + run.stderr).strip().splitlines()
            print(f"CalculiX    {text[-1] if text else 'found'} ({ccx})")
        except (OSError, subprocess.TimeoutExpired) as exc:
            ok = False
            print(f"CalculiX    FAILS TO RUN ({exc})")
    return 0 if ok else 1


def synthetic(args: argparse.Namespace) -> int:
    from precompute import synthetic as syn

    try:
        config = load_config(Path(args.exchanger))
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    folder = syn.build(config, Path(args.rom_root))
    print(f"Synthetic library written to {folder}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="precompute")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check-tools", help="report Python, CadQuery, gmsh and CalculiX versions")
    p.set_defaults(func=check_tools)
    p = sub.add_parser("synthetic", help="write the analytic step-response library")
    p.add_argument("--exchanger", default=str(REPO_ROOT / "data" / "exchanger"))
    p.add_argument("--rom-root", default=str(REPO_ROOT / "data" / "rom"))
    p.set_defaults(func=synthetic)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
