"""POST /api/measurements (FR-1..5)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter, ValidationError

from twin.api.errors import problem, require_token
from twin.api.services import Services
from twin.ingest import (
    MAX_BATCH,
    MAX_BODY_BYTES,
    BatchIn,
    BatchOrderError,
    IngestOut,
    MeasurementIn,
    OrderConflict,
)
from twin.storage import repo

router = APIRouter(tags=["measurements"])

_BODY = TypeAdapter(MeasurementIn | BatchIn)


_problem = problem


@router.post(
    "/measurements",
    status_code=202,
    response_model=IngestOut,
    summary="Ingest one measurement or a batch",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [
                            {"$ref": "#/components/schemas/MeasurementIn"},
                            {"$ref": "#/components/schemas/BatchIn"},
                        ]
                    }
                }
            },
        }
    },
    responses={409: {"description": "Out of order or conflicting duplicate"}, 413: {}, 422: {}},
)
async def post_measurements(request: Request) -> Any:
    require_token(request)
    services: Services = request.app.state.services

    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > MAX_BODY_BYTES:
        return _problem(413, "Request too large", "The body is over 2 MB. Send smaller batches.")
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return _problem(413, "Request too large", "The body is over 2 MB. Send smaller batches.")
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return _problem(422, "Invalid request", "The body is not valid JSON.")
    if isinstance(doc, dict) and isinstance(doc.get("measurements"), list):
        if len(doc["measurements"]) > MAX_BATCH:
            return _problem(
                413, "Batch too large", f"A batch holds at most {MAX_BATCH} measurements."
            )
        if not doc["measurements"]:
            return _problem(422, "Invalid request", "The batch is empty.")
    try:
        body = _BODY.validate_python(doc)
    except ValidationError as exc:
        parts = []
        for err in exc.errors()[:5]:
            loc = ".".join(
                str(x) for x in err.get("loc", ()) if x not in ("MeasurementIn", "BatchIn")
            )
            parts.append(f"{loc}: {err.get('msg')}" if loc else str(err.get("msg")))
        return _problem(422, "Invalid request", "; ".join(parts))

    items = body.measurements if isinstance(body, BatchIn) else [body]
    try:
        res = services.ingestor.ingest(items)
    except BatchOrderError as exc:
        return _problem(422, "Invalid request", str(exc))
    except OrderConflict as exc:
        last = None if exc.last_ts_us is None else repo.ts_to_iso(exc.last_ts_us)
        return _problem(409, "Out of order", exc.detail, last_timestamp=last)
    services.worker.wake(res.last_ts_us)
    return JSONResponse(
        IngestOut(
            accepted=res.accepted,
            duplicates=res.duplicates,
            last_timestamp=None if res.last_ts_us is None else repo.ts_to_iso(res.last_ts_us),
        ).model_dump(),
        status_code=202,
    )


def install_openapi(app: FastAPI) -> None:
    """Add the request-body models of POST /measurements to the OpenAPI components."""

    def custom() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title, version=app.version, description=app.description, routes=app.routes
        )
        defs = _BODY.json_schema(ref_template="#/components/schemas/{model}").get("$defs", {})
        schema.setdefault("components", {}).setdefault("schemas", {}).update(defs)
        app.openapi_schema = schema
        return schema

    app.openapi = custom  # type: ignore[method-assign]
