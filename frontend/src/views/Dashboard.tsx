import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";
import { getJSON, UnreachableError } from "../api/client";
import { connectStream } from "../api/sse";
import type { LocationOut, ResultsOut, StateOut } from "../api/types";
import { ExchangerView } from "../components/ExchangerView";
import { LocationPanel } from "../components/LocationPanel";
import { NoData, Unreachable } from "../components/EmptyStates";
import { SafetyFooter } from "../components/SafetyFooter";
import { StatusStrip } from "../components/StatusStrip";
import { TimeSeriesChart } from "../components/TimeSeriesChart";
import { initialState, liveStatus, reducer } from "../state/store";

const RETRY_MS = 3000;

export function Dashboard() {
  const [s, dispatch] = useReducer(reducer, initialState);
  const lastTs = useRef<string | null>(null);
  lastTs.current = s.results.length ? s.results[s.results.length - 1]!.timestamp : null;
  const selected = s.selected;

  const loadState = useCallback(async () => {
    try {
      dispatch({ type: "state", state: await getJSON<StateOut>("/state") });
      return true;
    } catch (err) {
      if (err instanceof UnreachableError) dispatch({ type: "unreachable" });
      return false;
    }
  }, []);

  const loadResults = useCallback(async (location: string, from: string | null) => {
    try {
      const r = await getJSON<ResultsOut>("/results", { location, from: from ?? undefined });
      dispatch({ type: "results", location, points: r.points, replace: from === null });
    } catch (err) {
      if (err instanceof UnreachableError) dispatch({ type: "unreachable" });
    }
  }, []);

  // initial load, with retry while the service is unreachable
  useEffect(() => {
    let stop = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const attempt = async () => {
      const ok = await loadState();
      if (ok) {
        try {
          dispatch({ type: "locations", locations: await getJSON<LocationOut[]>("/locations") });
        } catch {
          /* shown by the state call */
        }
      }
      if (!ok && !stop) timer = setTimeout(attempt, RETRY_MS);
    };
    void attempt();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [loadState]);

  useEffect(() => {
    if (selected) void loadResults(selected, null);
  }, [selected, loadResults]);

  // live updates; on every update (and after a reconnect) refetch from the last timestamp
  useEffect(() => {
    if (!selected) return;
    return connectStream({
      onUpdate: (event) => {
        dispatch({ type: "update", event });
        void loadResults(selected, lastTs.current);
      },
      onStatus: (event) => dispatch({ type: "status", event }),
      onReconnect: () => {
        void loadState();
        void loadResults(selected, lastTs.current);
      },
      onDisconnect: () => dispatch({ type: "unreachable" }),
    });
  }, [selected, loadResults, loadState]);

  const times = useMemo(() => s.results.map((p) => Date.parse(p.timestamp) / 1000), [s.results]);
  const series = useMemo(
    () => [{ label: "Stress", colour: "#06D6A0", values: s.results.map((p) => p.sigma_eq_mpa) }],
    [s.results],
  );

  const st = s.state;
  const loc = st?.locations.find((l) => l.id === selected) ?? null;
  const noData = liveStatus(s) === "no-data";

  return (
    <div className="page">
      <StatusStrip s={s} />
      {s.connection === "unreachable" && !st && <Unreachable />}
      {st && (
        <main className="grid">
          <section className="panel view-panel">
            <ExchangerView
              lengthMm={st.exchanger.shell_length_mm}
              diameterMm={st.exchanger.shell_inner_diameter_mm}
              locations={s.locations}
              values={st.locations}
              selected={selected}
              onSelect={(id) => dispatch({ type: "select", id })}
            />
          </section>
          <div className="side">
            {noData ? <NoData /> : loc && <LocationPanel loc={loc} />}
            <nav className="panel location-list" aria-label="Critical locations">
              {s.locations.map((l) => (
                <button
                  key={l.id}
                  className={l.id === selected ? "selected" : ""}
                  aria-pressed={l.id === selected}
                  onClick={() => dispatch({ type: "select", id: l.id })}
                >
                  {l.name}
                </button>
              ))}
            </nav>
          </div>
          <div className="charts">
            <TimeSeriesChart
              title={`Stress at ${loc?.name ?? "selected location"}`}
              unit="MPa"
              times={times}
              series={series}
            />
          </div>
        </main>
      )}
      <SafetyFooter text={st?.safety_notice} />
    </div>
  );
}
