/** Marker bands (spec C1, 9.2). Thresholds are configurable (open question 6). */
export type BandKind = "damage" | "utilisation";
export type Band = 1 | 2 | 3 | 4;

export const DEFAULT_THRESHOLDS: Record<BandKind, readonly [number, number, number]> = {
  damage: [0.1, 0.5, 1.0],
  utilisation: [0.5, 0.8, 1.0],
};

export const BAND_COLOURS: Record<Band, string> = {
  1: "#06D6A0", // Sea Green
  2: "#FFC145", // Marigold
  3: "#F78C6B", // Coral
  4: "#EF476F", // Raspberry
};

/** Lower edge inclusive: exactly 0.1 damage is band 2, exactly 1.0 is band 4. */
export function bandFor(
  kind: BandKind,
  value: number,
  thresholds: readonly [number, number, number] = DEFAULT_THRESHOLDS[kind],
): Band {
  const [a, b, c] = thresholds;
  if (value >= c) return 4;
  if (value >= b) return 3;
  if (value >= a) return 2;
  return 1;
}

export function bandLabel(kind: BandKind, band: Band): string {
  const [a, b, c] = DEFAULT_THRESHOLDS[kind];
  const edges = [`< ${a}`, `${a}–${b}`, `${b}–${c}`, `≥ ${c}`];
  return edges[band - 1] ?? "";
}
