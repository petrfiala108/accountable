import { describe, expect, it } from "vitest";
import { bandFor, bandLabel } from "../src/lib/bands";

describe("bandFor", () => {
  it("damage edges 0.1 / 0.5 / 1.0, lower edge inclusive", () => {
    expect(bandFor("damage", 0)).toBe(1);
    expect(bandFor("damage", 0.0999)).toBe(1);
    expect(bandFor("damage", 0.1)).toBe(2);
    expect(bandFor("damage", 0.4999)).toBe(2);
    expect(bandFor("damage", 0.5)).toBe(3);
    expect(bandFor("damage", 0.9999)).toBe(3);
    expect(bandFor("damage", 1.0)).toBe(4);
    expect(bandFor("damage", 7)).toBe(4);
  });
  it("utilisation edges 0.5 / 0.8 / 1.0", () => {
    expect(bandFor("utilisation", 0.49)).toBe(1);
    expect(bandFor("utilisation", 0.5)).toBe(2);
    expect(bandFor("utilisation", 0.8)).toBe(3);
    expect(bandFor("utilisation", 1.0)).toBe(4);
  });
  it("custom thresholds", () => {
    expect(bandFor("damage", 0.2, [0.3, 0.6, 0.9])).toBe(1);
  });
  it("labels show the numbers", () => {
    expect(bandLabel("damage", 1)).toBe("< 0.1");
    expect(bandLabel("damage", 4)).toBe("≥ 1");
    expect(bandLabel("utilisation", 2)).toBe("0.5–0.8");
  });
});
