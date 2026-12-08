import { describe, expect, it, vi } from "vitest";
import { connectStream, mergeByTimestamp, type EventSourceFactory } from "../src/api/sse";

class FakeSource {
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  listeners = new Map<string, (ev: Event) => void>();
  closed = false;
  addEventListener(type: string, fn: (ev: Event) => void) {
    this.listeners.set(type, fn);
  }
  close() {
    this.closed = true;
  }
  emit(type: string, data: unknown) {
    this.listeners.get(type)?.({ data: JSON.stringify(data) } as MessageEvent);
  }
}

const pt = (sec: number, v = sec) => ({
  timestamp: new Date(Date.UTC(2026, 11, 8, 10, 0, sec)).toISOString(),
  v,
});

describe("connectStream", () => {
  it("dispatches events and signals a reconnect only after a loss", () => {
    const src = new FakeSource();
    const factory = (() => src) as unknown as EventSourceFactory;
    const h = { onUpdate: vi.fn(), onStatus: vi.fn(), onReconnect: vi.fn(), onDisconnect: vi.fn() };
    const close = connectStream(h, factory);
    src.onopen?.(new Event("open"));
    expect(h.onReconnect).not.toHaveBeenCalled();
    src.emit("update", { timestamp: "t", locations: [] });
    src.emit("status", { worker: "idle" });
    expect(h.onUpdate).toHaveBeenCalledWith({ timestamp: "t", locations: [] });
    expect(h.onStatus).toHaveBeenCalledWith({ worker: "idle" });
    src.onerror?.(new Event("error"));
    src.onerror?.(new Event("error"));
    expect(h.onDisconnect).toHaveBeenCalledTimes(1);
    src.onopen?.(new Event("open"));
    expect(h.onReconnect).toHaveBeenCalledTimes(1);
    close();
    expect(src.closed).toBe(true);
  });
});

describe("reconnect refetch", () => {
  it("refetching from the last timestamp leaves no gaps and no duplicates", () => {
    const held = [pt(0), pt(1), pt(2), pt(3)];
    // the refetch is inclusive of the last held timestamp, so it overlaps by one point
    const refetched = [pt(3), pt(4), pt(5), pt(6)];
    const merged = mergeByTimestamp(held, refetched);
    expect(merged.map((p) => p.v)).toEqual([0, 1, 2, 3, 4, 5, 6]);
  });
  it("out-of-order input is sorted, later copies win", () => {
    const merged = mergeByTimestamp([pt(2, 20), pt(0)], [pt(1), pt(2, 99)]);
    expect(merged.map((p) => p.v)).toEqual([0, 1, 99]);
  });
  it("empty incoming returns the same array", () => {
    const held = [pt(0)];
    expect(mergeByTimestamp(held, [])).toBe(held);
  });
});
