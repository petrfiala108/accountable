import type { DashboardState } from "../state/store";
import { liveStatus } from "../state/store";
import { formatSeconds, formatTime } from "../lib/format";

export function StatusStrip({ s }: { s: DashboardState }) {
  const status = liveStatus(s);
  const st = s.state;
  const w = st?.worker;
  let text: string;
  switch (status) {
    case "live":
      text = "Live";
      break;
    case "lagging":
      text = w?.lag_s == null ? "Catching up" : `Catching up: ${formatSeconds(w.lag_s)} behind`;
      break;
    case "no-data":
      text = "No data";
      break;
    case "unreachable":
      text = "Cannot reach the service. Retrying…";
      break;
    default:
      text = "Connecting…";
  }
  return (
    <header className="strip">
      <span className="strip-title">Exchanger twin</span>
      {st && (
        <span className="strip-name">
          {st.exchanger.name}
          {st.exchanger.example && <span className="badge badge-alert">Example data</span>}
        </span>
      )}
      <span className={`strip-status status-${status}`} data-testid="status-text">
        <span className="dot" aria-hidden />
        {text}
      </span>
      {w && (
        <span className="strip-item">
          last data <span className="num">{formatTime(w.last_received)}</span>
        </span>
      )}
      {w && status !== "no-data" && (
        <span className="strip-item">
          lag <span className="num">{formatSeconds(w.lag_s)}</span>
        </span>
      )}
      <span className="strip-spacer" />
      {st && (
        <span className="strip-item">
          Config v<span className="num">{st.exchanger.geometry_version}</span> · Calib{" "}
          <span className="num">{st.exchanger.calibration_version}</span> · ROM {st.run.rom_kind}
        </span>
      )}
    </header>
  );
}
