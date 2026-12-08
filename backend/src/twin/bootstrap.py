"""Startup sequence (spec 5.4): config -> ROM library -> database -> bind check -> worker."""

from __future__ import annotations

from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version

from twin.api.services import Broadcaster, Services, Settings, StartupError, check_bind
from twin.chain import Chain
from twin.config import ConfigError, load_config
from twin.ingest import Ingestor
from twin.rom.library import LibraryError, load
from twin.storage import repo
from twin.storage import schema as s
from twin.worker import Worker


def software_version() -> str:
    try:
        return version("twin")
    except PackageNotFoundError:
        return "0+unknown"


def build_services(settings: Settings) -> Services:
    try:
        config = load_config(settings.exchanger_dir)
    except ConfigError as exc:
        raise StartupError(f"Configuration error: {exc}") from exc

    rom_dir = settings.rom_root / config.rom_dir_name
    try:
        library = load(rom_dir, tuple(loc.id for loc in config.geometry.locations))
    except LibraryError as exc:
        raise StartupError(str(exc)) from exc
    fingerprint = config.run_fingerprint(library.manifest_bytes)

    check_bind(settings)

    engine = s.make_engine(settings.db_path)
    with engine.begin() as conn:
        if repo.get_meta(conn, "schema_version") is None:
            repo.set_meta(conn, "schema_version", str(s.SCHEMA_VERSION))
            repo.set_meta(conn, "fingerprint", fingerprint)
            repo.set_meta(conn, "rom_key", config.rom_key)
        if repo.current_run(conn) is None:
            conn.execute(
                s.run.insert().values(
                    fingerprint=fingerprint,
                    rom_key=config.rom_key,
                    created=datetime.now(UTC).isoformat(),
                    software_version=software_version(),
                    initial_state_mode="steady",
                    notes=None,
                )
            )

    broadcaster = Broadcaster()
    worker = Worker(engine, Chain(config, library), broadcaster.publish)
    return Services(
        settings=settings,
        config=config,
        library=library,
        engine=engine,
        ingestor=Ingestor(engine),
        worker=worker,
        broadcaster=broadcaster,
        fingerprint=fingerprint,
        software_version=software_version(),
    )
