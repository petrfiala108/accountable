import type { components } from "./schema";

export type StateOut = components["schemas"]["StateOut"];
export type LocationStateOut = components["schemas"]["LocationStateOut"];
export type LocationOut = components["schemas"]["LocationOut"];
export type ResultsOut = components["schemas"]["ResultsOut"];
export type ResultPoint = components["schemas"]["ResultPoint"];
export type WorkerOut = components["schemas"]["WorkerOut"];

/** SSE `update` payload (worker._queue_update). */
export interface UpdateEvent {
  timestamp: string;
  locations: Array<{
    id: string;
    sigma_eq_mpa: number;
    metal_temperature_c: number;
    utilisation: number;
    fatigue: number;
    creep: number;
    damage_total: number;
    time_not_assessed_s: number;
    flags: number;
    flag_names: string[];
    reasons: string[];
    valid: boolean;
  }>;
}

/** SSE `status` payload (worker.status_payload). */
export type StatusEvent = WorkerOut;
