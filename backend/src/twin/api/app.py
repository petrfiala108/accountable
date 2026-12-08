"""FastAPI factory: problem+json errors, token check, routers, static frontend."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from twin.api import measurements, results, state, stream
from twin.api.errors import ProblemError, problem
from twin.api.services import Services

log = logging.getLogger("twin.api")


def _validation_detail(exc: RequestValidationError) -> str:
    parts = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(x) for x in err.get("loc", ()) if x != "body")
        parts.append(f"{loc}: {err.get('msg')}" if loc else str(err.get("msg")))
    return "; ".join(parts)


def create_app(services: Services, start_worker: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if start_worker:
            services.worker.start()
        try:
            yield
        finally:
            if start_worker:
                services.worker.stop()

    app = FastAPI(
        title="Exchanger twin",
        version=services.software_version,
        description="Not validated. Not for safety decisions or EN 13445 compliance.",
        lifespan=lifespan,
    )
    app.state.services = services

    @app.exception_handler(ProblemError)
    async def _problem(_r: Request, exc: ProblemError) -> JSONResponse:
        return problem(exc.status, exc.title, exc.detail, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_r: Request, exc: RequestValidationError) -> JSONResponse:
        return problem(422, "Invalid request", _validation_detail(exc))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_r: Request, exc: StarletteHTTPException) -> JSONResponse:
        return problem(exc.status_code, str(exc.detail), str(exc.detail))

    @app.exception_handler(HTTPException)
    async def _http2(_r: Request, exc: HTTPException) -> JSONResponse:
        return problem(exc.status_code, str(exc.detail), str(exc.detail))

    @app.exception_handler(Exception)
    async def _crash(_r: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return problem(500, "Internal error", "The service hit an unexpected error. See its log.")

    if services.settings.dev_origin and services.settings.frontend_dist is None:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[services.settings.dev_origin],
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )

    for module in (measurements, results, state, stream):
        app.include_router(module.router, prefix="/api")

    measurements.install_openapi(app)

    dist = services.settings.frontend_dist
    if dist is not None and (dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app
