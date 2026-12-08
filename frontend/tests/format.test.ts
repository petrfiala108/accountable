import { describe, expect, it } from "vitest";
import {
  formatDamage,
  formatFlow,
  formatHours,
  formatPressure,
  formatSeconds,
  formatStress,
  formatTemperature,
  formatTime,
  formatUtilisation,
} from "../src/lib/format";

describe("every quantity shows its unit", () => {
  it("stress, temperature, flow, pressure, hours", () => {
    expect(formatStress(142.4)).toBe("142 MPa");
    expect(formatTemperature(212.6)).toBe("213 °C");
    expect(formatFlow(12.5)).toBe("12.5 kg/s");
    expect(formatPressure(18)).toBe("18.0 bar g");
    expect(formatHours(5400)).toBe("1.5 h");
    expect(formatUtilisation(0.614)).toBe("0.61 Rp");
  });
  it("seconds scale to min and h", () => {
    expect(formatSeconds(3)).toBe("3 s");
    expect(formatSeconds(720)).toBe("12 min");
    expect(formatSeconds(36000)).toBe("10.0 h");
  });
  it("missing values show a dash", () => {
    expect(formatStress(null)).toBe("–");
    expect(formatTemperature(undefined)).toBe("–");
    expect(formatDamage(Number.NaN)).toBe("–");
  });
});

describe("damage format", () => {
  it("plain fraction, exponent when tiny", () => {
    expect(formatDamage(0)).toBe("0");
    expect(formatDamage(0.0123)).toBe("0.0123");
    expect(formatDamage(1.25)).toBe("1.2500");
    expect(formatDamage(3.3e-9)).toBe("3.3e-9");
  });
});

describe("timestamps", () => {
  it("in the given time zone (local by default)", () => {
    expect(formatTime("2026-12-08T10:15:03Z", "UTC")).toBe("10:15:03");
    expect(formatTime("2026-12-08T10:15:03Z", "Europe/Prague")).toBe("11:15:03");
    expect(formatTime(null)).toBe("–");
  });
});
