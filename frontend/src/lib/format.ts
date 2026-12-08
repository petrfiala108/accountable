/** Every number carries its unit (spec C3). */

const DASH = "–";

function finite(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function formatStress(mpa: number | null | undefined): string {
  return finite(mpa) ? `${Math.round(mpa)} MPa` : DASH;
}

export function formatTemperature(c: number | null | undefined): string {
  return finite(c) ? `${Math.round(c)} °C` : DASH;
}

export function formatFlow(kgS: number | null | undefined): string {
  return finite(kgS) ? `${kgS.toFixed(1)} kg/s` : DASH;
}

export function formatPressure(barG: number | null | undefined): string {
  return finite(barG) ? `${barG.toFixed(1)} bar g` : DASH;
}

export function formatUtilisation(u: number | null | undefined): string {
  return finite(u) ? `${u.toFixed(2)} Rp` : DASH;
}

/** Damage is a plain fraction (1.0 = end of life). Tiny values in exponent form. */
export function formatDamage(d: number | null | undefined): string {
  if (!finite(d)) return DASH;
  if (d === 0) return "0";
  if (Math.abs(d) < 1e-4) return d.toExponential(1);
  return d.toFixed(4);
}

export function formatHours(seconds: number | null | undefined): string {
  return finite(seconds) ? `${(seconds / 3600).toFixed(1)} h` : DASH;
}

export function formatSeconds(seconds: number | null | undefined): string {
  if (!finite(seconds)) return DASH;
  if (seconds < 120) return `${Math.round(seconds)} s`;
  if (seconds < 7200) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

/** Local time by default; pass a time zone for tests. */
export function formatTime(iso: string | null | undefined, timeZone?: string): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  return d.toLocaleTimeString("en-GB", { hour12: false, timeZone });
}

export function formatDateTime(iso: string | null | undefined, timeZone?: string): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  return d.toLocaleString("en-GB", { hour12: false, timeZone });
}
