/** Plain-English flag text (spec 9.2, C2). Mirrors twin.validity.REASON. */
export const FLAG_REASON: Record<string, string> = {
  FROM_FLAGGED_INPUT: "Sensor value flagged",
  GAP_FILLED: "Data gap filled",
  UNKNOWN_INITIAL_STATE: "Start-up: history still filling",
  OUT_OF_ROM_RANGE: "Outside precomputed flows",
  OUT_OF_CALIBRATED_RANGE: "Outside calibrated range",
  UNCALIBRATED: "Not calibrated",
  PHASE_CHANGE_RISK: "Fluid close to boiling",
  CREEP_DATA_CLAMPED: "Outside creep data",
  PLASTICITY_CORRECTION: "Plasticity correction applied",
};
