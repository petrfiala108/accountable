/** SSE client with reconnect. After a reconnect the caller refetches from its last timestamp;
 * mergeByTimestamp then removes the overlap, so there are no gaps and no duplicates. */

import type { StatusEvent, UpdateEvent } from "./types";

export interface StreamHandlers {
  onUpdate(e: UpdateEvent): void;
  onStatus(e: StatusEvent): void;
  /** Called after the connection came back; refetch from the last timestamp you hold. */
  onReconnect(): void;
  onDisconnect?(): void;
}

type EventSourceLike = Pick<EventSource, "addEventListener" | "close"> & {
  onopen: ((ev: Event) => void) | null;
  onerror: ((ev: Event) => void) | null;
};
export type EventSourceFactory = (url: string) => EventSourceLike;

export function connectStream(
  handlers: StreamHandlers,
  factory: EventSourceFactory = (url) => new EventSource(url),
  url = "/api/stream",
): () => void {
  const es = factory(url);
  let opened = false;
  let lost = false;
  es.onopen = () => {
    if (opened && lost) handlers.onReconnect();
    opened = true;
    lost = false;
  };
  es.onerror = () => {
    if (!lost) handlers.onDisconnect?.();
    lost = true;
  };
  es.addEventListener("update", (ev) => handlers.onUpdate(JSON.parse((ev as MessageEvent).data)));
  es.addEventListener("status", (ev) => handlers.onStatus(JSON.parse((ev as MessageEvent).data)));
  return () => es.close();
}

/** Merge points sorted by timestamp; later copies of the same timestamp replace earlier ones. */
export function mergeByTimestamp<T extends { timestamp: string }>(
  current: T[],
  incoming: T[],
): T[] {
  if (incoming.length === 0) return current;
  const byTs = new Map<string, T>();
  for (const p of current) byTs.set(p.timestamp, p);
  for (const p of incoming) byTs.set(p.timestamp, p);
  return [...byTs.values()].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
}
