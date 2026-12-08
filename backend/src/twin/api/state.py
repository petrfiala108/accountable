"""GET /api/state, /api/locations, /api/health."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from twin.api.services import Services
from twin.damage.accumulate import METHOD
from twin.storage import repo
from twin.validity import is_valid, names, reasons

router = APIRouter(tags=["state"])

SAFETY_NOTICE = "Not validated. Not for safety decisions or EN 13445 compliance."


class WorkerOut(BaseModel):
    worker: str
    lag_s: float | None = Field(description="newest received - newest processed timestamp (s)")
    error: str | None
    last_processed: str | None
    last_received: str | None


class RunOut(BaseModel):
    fingerprint: str
    rom_key: str
    rom_kind: str
    created: str
    software_version: str
    initial_state_mode: str


class ExchangerOut(BaseModel):
    name: str
    example: bool
    geometry_version: int
    calibration_version: int
    shell_length_mm: float
    shell_inner_diameter_mm: float


class LocationStateOut(BaseModel):
    id: str
    name: str
    timestamp: str | None
    sigma_eq_mpa: float | None = Field(description="Tresca equivalent of the stress tensor (MPa)")
    metal_temperature_c: float | None
    utilisation: float | None = Field(description="sigma_eq / Rp0.2/T at the metal temperature")
    fatigue: float | None
    creep: float | None
    damage_total: float | None = Field(description="D_f + D_c, MVP approximation")
    time_not_assessed_s: float | None
    flags: int
    flag_names: list[str]
    reasons: list[str]
    valid: bool


class StateOut(BaseModel):
    run: RunOut
    exchanger: ExchangerOut
    worker: WorkerOut
    measurement_count: int
    method: str
    safety_notice: str
    locations: list[LocationStateOut]


class LocationOut(BaseModel):
    id: str
    name: str
    position_mm: tuple[float, float, float]
    part: str
    stress_type: str
    weld_class: int | None
    surface: str | None


class HealthOut(BaseModel):
    status: str


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    return HealthOut(status="ok")


@router.get("/locations", response_model=list[LocationOut])
def locations(request: Request) -> list[LocationOut]:
    services: Services = request.app.state.services
    return [
        LocationOut(
            id=loc.id,
            name=loc.name,
            position_mm=loc.position_mm,
            part=loc.part,
            stress_type=loc.stress_type,
            weld_class=loc.weld_class,
            surface=loc.surface,
        )
        for loc in services.config.geometry.locations
    ]


@router.get("/state", response_model=StateOut)
def get_state(request: Request) -> StateOut:
    services: Services = request.app.state.services
    cfg = services.config
    locs = []
    with services.engine.connect() as conn:
        run = repo.current_run(conn)
        count = repo.measurement_count(conn)
        for loc in cfg.geometry.locations:
            r = repo.latest_result(conn, loc.id)
            d = repo.latest_damage(conn, loc.id)
            flags = int(r["flags"]) if r else 0
            locs.append(
                LocationStateOut(
                    id=loc.id,
                    name=loc.name,
                    timestamp=repo.ts_to_iso(r["ts_us"]) if r else None,
                    sigma_eq_mpa=r["sigma_eq_mpa"] if r else None,
                    metal_temperature_c=r["metal_temperature_c"] if r else None,
                    utilisation=r["utilisation"] if r else None,
                    fatigue=d["fatigue"] if d else None,
                    creep=d["creep"] if d else None,
                    damage_total=d["total"] if d else None,
                    time_not_assessed_s=d["time_not_assessed_s"] if d else None,
                    flags=flags,
                    flag_names=names(flags),
                    reasons=reasons(flags),
                    valid=bool(r) and is_valid(flags),
                )
            )
    assert run is not None
    return StateOut(
        run=RunOut(
            fingerprint=run["fingerprint"],
            rom_key=run["rom_key"],
            rom_kind=str(services.library.manifest.get("kind", "unknown")),
            created=run["created"],
            software_version=run["software_version"],
            initial_state_mode=run["initial_state_mode"],
        ),
        exchanger=ExchangerOut(
            name=cfg.geometry.name,
            example=cfg.geometry.example,
            geometry_version=cfg.geometry.version,
            calibration_version=cfg.calibration.version,
            shell_length_mm=cfg.geometry.shell.length_mm,
            shell_inner_diameter_mm=cfg.geometry.shell.inner_diameter_mm,
        ),
        worker=WorkerOut(**services.worker.status_payload()),
        measurement_count=count,
        method=METHOD,
        safety_notice=SAFETY_NOTICE,
        locations=locs,
    )
