"""GET /api/results. Phase 1: 1-second resolution only."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime, BaseModel

from twin.api.errors import ProblemError
from twin.api.services import Services
from twin.storage import repo
from twin.storage import schema as s
from twin.validity import is_valid

router = APIRouter(tags=["results"])

MAX_POINTS = 20_000


class ResultPoint(BaseModel):
    timestamp: str
    tube_temperature_c: float
    tube_htc_w_m2k: float
    shell_temperature_c: float
    shell_htc_w_m2k: float
    metal_temperature_c: float
    sxx_mpa: float
    syy_mpa: float
    szz_mpa: float
    sxy_mpa: float
    syz_mpa: float
    sxz_mpa: float
    sigma_eq_mpa: float
    sigma_n_mpa: float
    utilisation: float
    flags: int
    valid: bool


class ResultsOut(BaseModel):
    location: str
    resolution: str
    points: list[ResultPoint]


def _us(dt: datetime | None) -> int | None:
    return None if dt is None else repo.dt_to_us(dt)


@router.get("/results", response_model=ResultsOut)
def get_results(
    request: Request,
    location: str,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    resolution: str = "1s",
) -> ResultsOut:
    services: Services = request.app.state.services
    ids = {loc.id for loc in services.config.geometry.locations}
    if location not in ids:
        raise ProblemError(404, "Unknown location", f"No location '{location}'.")
    if resolution not in ("1s", "auto"):
        raise ProblemError(400, "Unsupported resolution", "Only 1s is available in this version.")
    with services.engine.connect() as conn:
        rows = repo.range_query(conn, s.result, "ts_us", _us(from_), _us(to), location, MAX_POINTS)
    points = []
    for r in rows:
        ts = r.pop("ts_us")
        r.pop("location")
        points.append(ResultPoint(timestamp=repo.ts_to_iso(ts), valid=is_valid(r["flags"]), **r))
    return ResultsOut(location=location, resolution="1s", points=points)
