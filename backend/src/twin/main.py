"""Command line: `twin serve`, `twin openapi`."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader (KEY=VALUE lines). Existing environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _settings(args: argparse.Namespace):  # type: ignore[no-untyped-def]
    from twin.api.services import Settings

    dist = Path(args.frontend_dist) if args.frontend_dist else None
    return Settings(
        db_path=Path(args.db),
        exchanger_dir=Path(args.exchanger),
        rom_root=Path(args.rom_root),
        host=args.host,
        port=args.port,
        ingest_token=os.environ.get("TWIN_INGEST_TOKEN", ""),
        frontend_dist=dist,
        dev_origin=None if dist else os.environ.get("TWIN_DEV_ORIGIN", "http://localhost:5173"),
    )


def _common(p: argparse.ArgumentParser) -> None:
    env = os.environ
    p.add_argument(
        "--db", default=env.get("TWIN_DB_PATH") or str(REPO_ROOT / "data" / "twin.sqlite")
    )
    p.add_argument("--exchanger", default=str(REPO_ROOT / "data" / "exchanger"))
    p.add_argument("--rom-root", default=str(REPO_ROOT / "data" / "rom"))
    p.add_argument("--host", default=env.get("TWIN_BIND") or "127.0.0.1")
    p.add_argument("--port", type=int, default=int(env.get("TWIN_PORT") or "8000"))
    p.add_argument("--frontend-dist", default=None, help="serve the built dashboard from here")


def serve(args: argparse.Namespace) -> int:
    import uvicorn

    from twin.api.app import create_app
    from twin.api.services import StartupError
    from twin.bootstrap import build_services

    try:
        services = build_services(_settings(args))
    except StartupError as exc:
        print(f"Cannot start: {exc}", file=sys.stderr)
        return 2
    app = create_app(services)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", access_log=False)
    return 0


def openapi(args: argparse.Namespace) -> int:
    from twin.api.app import create_app
    from twin.bootstrap import build_services

    with tempfile.TemporaryDirectory() as tmp:
        args.db = str(Path(tmp) / "openapi.sqlite")
        services = build_services(_settings(args))
        schema = create_app(services, start_worker=False).openapi()
        services.engine.dispose()
    out = json.dumps(schema, indent=2)
    if args.output:
        Path(args.output).write_text(out + "\n", encoding="utf-8")
    else:
        print(out)
    return 0


def main(argv: list[str] | None = None) -> int:
    _load_dotenv(REPO_ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(prog="twin", description="Exchanger digital twin service")
    sub = parser.add_subparsers(dest="command", required=True)
    p_serve = sub.add_parser("serve", help="run the service")
    _common(p_serve)
    p_serve.set_defaults(func=serve)
    p_api = sub.add_parser("openapi", help="write the OpenAPI schema")
    _common(p_api)
    p_api.add_argument("--output", default=None)
    p_api.set_defaults(func=openapi)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
