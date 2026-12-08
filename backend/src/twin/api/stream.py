"""GET /api/stream: Server-Sent Events (FR-35)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from twin.api.services import Broadcaster, Services

router = APIRouter(tags=["stream"])

KEEPALIVE_S = 15.0


@router.get("/stream", response_class=StreamingResponse)
async def stream(request: Request) -> StreamingResponse:
    services: Services = request.app.state.services

    async def events() -> AsyncIterator[str]:
        q = services.broadcaster.subscribe()
        try:
            yield "retry: 2000\n\n"
            yield Broadcaster.format("status", services.worker.status_payload())
            while not await request.is_disconnected():
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=KEEPALIVE_S)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield msg
        finally:
            services.broadcaster.unsubscribe(q)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
