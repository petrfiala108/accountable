const EXAMPLE = `{
  "timestamp": "2026-12-08T10:15:00+01:00",
  "tube":  { "flow_kg_s": 12.0, "pressure_bar_g": 20.0, "temperature_c": 180.0 },
  "shell": { "flow_kg_s": 30.0, "pressure_bar_g": 6.0, "temperature_c": 95.0 }
}`;

export function NoData() {
  return (
    <section className="panel empty" data-testid="no-data">
      <h2>No measurements received</h2>
      <p>
        Send data to <code className="num">POST /api/measurements</code>. Example payload:
      </p>
      <pre className="num">{EXAMPLE}</pre>
    </section>
  );
}

export function Unreachable() {
  return (
    <section className="panel empty" data-testid="unreachable">
      <h2>Cannot reach the service. Retrying…</h2>
      <p>
        Start it with <code className="num">npm run dev</code> or{" "}
        <code className="num">uv run twin serve</code>.
      </p>
    </section>
  );
}
