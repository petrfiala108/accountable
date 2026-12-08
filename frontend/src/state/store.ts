/** Dashboard state: a reducer, so the transitions are testable without React. */
import type { LocationOut, ResultPoint, StateOut, StatusEvent, UpdateEvent } from "../api/types";
import { mergeByTimestamp } from "../api/sse";

export type Connection = "connecting" | "online" | "unreachable";

export interface DashboardState {
  connection: Connection;
  state: StateOut | null;
  locations: LocationOut[];
  selected: string | null;
  results: ResultPoint[];
}

export type Action =
  | { type: "state"; state: StateOut }
  | { type: "locations"; locations: LocationOut[] }
  | { type: "unreachable" }
  | { type: "select"; id: string }
  | { type: "results"; location: string; points: ResultPoint[]; replace?: boolean }
  | { type: "update"; event: UpdateEvent }
  | { type: "status"; event: StatusEvent };

export const initialState: DashboardState = {
  connection: "connecting",
  state: null,
  locations: [],
  selected: null,
  results: [],
};

export function reducer(s: DashboardState, a: Action): DashboardState {
  switch (a.type) {
    case "state":
      return { ...s, connection: "online", state: a.state };
    case "locations":
      return { ...s, locations: a.locations, selected: s.selected ?? a.locations[0]?.id ?? null };
    case "unreachable":
      return { ...s, connection: "unreachable" };
    case "select":
      return a.id === s.selected ? s : { ...s, selected: a.id, results: [] };
    case "results":
      if (a.location !== s.selected) return s;
      return { ...s, results: a.replace ? a.points : mergeByTimestamp(s.results, a.points) };
    case "update": {
      if (!s.state) return s;
      const byId = new Map(a.event.locations.map((l) => [l.id, l]));
      const locations = s.state.locations.map((loc) => {
        const u = byId.get(loc.id);
        if (!u) return loc;
        return {
          ...loc,
          timestamp: a.event.timestamp,
          sigma_eq_mpa: u.sigma_eq_mpa,
          metal_temperature_c: u.metal_temperature_c,
          utilisation: u.utilisation,
          fatigue: u.fatigue,
          creep: u.creep,
          damage_total: u.damage_total,
          time_not_assessed_s: u.time_not_assessed_s,
          flags: u.flags,
          flag_names: u.flag_names,
          reasons: u.reasons,
          valid: u.valid,
        };
      });
      return { ...s, connection: "online", state: { ...s.state, locations } };
    }
    case "status":
      if (!s.state) return s;
      return { ...s, connection: "online", state: { ...s.state, worker: a.event } };
  }
}

export const LAG_LIMIT_S = 5;

export type LiveStatus = "live" | "lagging" | "no-data" | "unreachable" | "connecting";

export function liveStatus(s: DashboardState): LiveStatus {
  if (s.connection === "unreachable") return "unreachable";
  if (!s.state) return "connecting";
  const w = s.state.worker;
  if (!w.last_received) return "no-data";
  if (w.lag_s === null || w.lag_s > LAG_LIMIT_S) return "lagging";
  return "live";
}
