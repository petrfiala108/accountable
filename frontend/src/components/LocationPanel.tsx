import type { LocationStateOut } from "../api/types";
import {
  formatDamage,
  formatHours,
  formatStress,
  formatTemperature,
  formatUtilisation,
} from "../lib/format";

export function LocationPanel({ loc }: { loc: LocationStateOut }) {
  return (
    <section className="panel location-panel" aria-label={`Current values at ${loc.name}`}>
      <div className="panel-head">
        <h2>{loc.name}</h2>
        <span
          className={`badge ${loc.valid ? "badge-ok" : "badge-alert"}`}
          data-testid="panel-validity"
        >
          {loc.timestamp === null ? "No result" : loc.valid ? "Valid" : "Flagged"}
        </span>
      </div>
      <dl className="values">
        <dt title="Tresca equivalent of the stress tensor">Stress</dt>
        <dd className="num" data-testid="panel-stress">
          {formatStress(loc.sigma_eq_mpa)}{" "}
          <span className="muted">({formatUtilisation(loc.utilisation)})</span>
        </dd>
        <dt>Metal temp</dt>
        <dd className="num" data-testid="panel-metal">
          {formatTemperature(loc.metal_temperature_c)}
        </dd>
        <dt title="Miner's rule over closed rainflow cycles">Fatigue damage</dt>
        <dd className="num" data-testid="panel-fatigue">
          {formatDamage(loc.fatigue)}
        </dd>
        <dt>Creep damage</dt>
        <dd className="num">{formatDamage(loc.creep)}</dd>
        <dt title="D_f + D_c: linear sum, MVP approximation">Total damage</dt>
        <dd className="num" data-testid="panel-total">
          {formatDamage(loc.damage_total)} <span className="badge">MVP approx.</span>
        </dd>
        <dt>Not assessed</dt>
        <dd className="num">{formatHours(loc.time_not_assessed_s)}</dd>
      </dl>
      {loc.reasons.length > 0 && (
        <p className="why" data-testid="panel-reasons">
          Why flagged: {loc.reasons.join(", ").toLowerCase()}
        </p>
      )}
    </section>
  );
}
