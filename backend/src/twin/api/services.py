"""Settings and the long-lived objects shared by the endpoints."""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from twin.config import Config
from twin.ingest import Ingestor
from twin.rom.library import RomLibrary
from twin.worker import Worker

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class Settings:
    db_path: Path
    exchanger_dir: Path
    rom_root: Path
    host: str = "127.0.0.1"
    port: int = 8000
    ingest_token: str = ""
    frontend_dist: Path | None = None
    dev_origin: str | None = "http://localhost:5173"


class StartupError(Exception):
    """The service cannot start. The message tells the user what to do."""


def check_bind(settings: Settings) -> None:
    """C6: a non-local bind needs an ingest token."""
    if settings.host not in LOCAL_HOSTS and not settings.ingest_token:
        raise StartupError(
            f"Refusing to listen on {settings.host} without an ingest token. "
            "Set TWIN_INGEST_TOKEN in .env, or bind to 127.0.0.1."
        )


class Broadcaster:
    """Fan-out of SSE events from the worker thread to the connected clients."""

    def __init__(self) -> None:
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]] = []
        self._lock = threading.Lock()

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subs.append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        with self._lock:
            self._subs = [(lp, s) for lp, s in self._subs if s is not q]

    @staticmethod
    def format(event: str, data: dict[str, Any]) -> str:
        return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"

    def publish(self, event: str, data: dict[str, Any]) -> None:
        msg = self.format(event, data)
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:

            def _put(q: asyncio.Queue[str] = q) -> None:
                if not q.full():
                    q.put_nowait(msg)

            try:
                loop.call_soon_threadsafe(_put)
            except RuntimeError:  # loop closed
                self.unsubscribe(q)


@dataclass
class Services:
    settings: Settings
    config: Config
    library: RomLibrary
    engine: Engine
    ingestor: Ingestor
    worker: Worker
    broadcaster: Broadcaster
    fingerprint: str
    software_version: str
    extra: dict[str, Any] = field(default_factory=dict)
