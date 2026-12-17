import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  getLiveEvents,
  getLiveStatus,
  LIVE_REFRESH_MS,
  LIVE_TABLES,
  RealtimeSync,
  resetLiveStore,
  TABLE_PATHS,
  type RealtimeClient,
} from "@/lib/realtime";

type Handler = (change: never) => void;
function fakeClient() {
  const handlers = new Map<string, Handler>();
  const filters: Record<string, unknown>[] = [];
  let statusCallback: (s: string) => void = () => {};
  const removed: unknown[] = [];
  const channel = {
    on(_type: "postgres_changes", filter: Record<string, unknown>, cb: Handler) {
      handlers.set(String(filter.table), cb);
      filters.push(filter);
      return channel;
    },
    subscribe(cb: (s: string) => void) {
      statusCallback = cb;
      return channel;
    },
  };
  const names: string[] = [];
  const client: RealtimeClient = {
    channel: (name: string) => {
      names.push(name);
      return channel as never;
    },
    removeChannel: (c: unknown) => void removed.push(c),
  };
  return { client, handlers, filters, names, removed, status: (s: string) => statusCallback(s) };
}
const emit = (h: ReturnType<typeof fakeClient>, table: string, change: object) => (h.handlers.get(table) as (c: object) => void)(change);
const matches = (matcher: (k: unknown) => boolean, path: string) => matcher([path, null]);

beforeEach(() => {
  vi.useFakeTimers();
  resetLiveStore();
});
afterEach(() => vi.useRealTimers());

describe("RealtimeSync", () => {
  it("opens ONE channel for the business and listens to every live table, filtered to it", () => {
    const h = fakeClient();
    new RealtimeSync(h.client, vi.fn()).start("biz-1");
    expect(h.names).toEqual(["business:biz-1"]);
    expect(h.filters.map((f) => f.table).sort()).toEqual([...LIVE_TABLES].sort());
    expect(h.filters.every((f) => f.filter === "business_id=eq.biz-1" && f.schema === "public" && f.event === "*")).toBe(true);
  });

  it("goes live when subscribed and shows offline when the connection fails", () => {
    const h = fakeClient();
    new RealtimeSync(h.client, vi.fn()).start("b");
    expect(getLiveStatus()).toBe("connecting");
    h.status("SUBSCRIBED");
    expect(getLiveStatus()).toBe("live");
    for (const bad of ["CHANNEL_ERROR", "TIMED_OUT", "CLOSED"]) {
      h.status("SUBSCRIBED");
      h.status(bad);
      expect(getLiveStatus()).toBe("offline");
    }
  });

  it("re-reads the affected screens (only those) once, however many events arrive", () => {
    const h = fakeClient();
    const mutate = vi.fn();
    new RealtimeSync(h.client, mutate).start("b");
    h.status("SUBSCRIBED");
    emit(h, "leads", { eventType: "INSERT", new: { id: "l1" }, commit_timestamp: "t1" });
    emit(h, "leads", { eventType: "UPDATE", new: { id: "l1" }, commit_timestamp: "t2" });
    emit(h, "notifications", { eventType: "INSERT", new: { id: "n1" }, commit_timestamp: "t3" });
    expect(mutate).not.toHaveBeenCalled(); // coalesced, not one request per event
    vi.advanceTimersByTime(300);
    expect(mutate).toHaveBeenCalledTimes(1);
    const matcher = mutate.mock.calls[0][0] as (k: unknown) => boolean;
    expect(matches(matcher, "/leads")).toBe(true);
    expect(matches(matcher, "/dashboard/summary")).toBe(true);
    expect(matches(matcher, "/notifications")).toBe(true);
    expect(matches(matcher, "/settings")).toBe(false); // untouched screens are not refetched
    expect(matches(matcher, "/billing/subscription")).toBe(false);
    expect(matcher("not-an-array")).toBe(false);
  });

  it("ignores a repeated event and rows the service refused", () => {
    const h = fakeClient();
    const mutate = vi.fn();
    new RealtimeSync(h.client, mutate).start("b");
    h.status("SUBSCRIBED");
    const change = { eventType: "INSERT", new: { id: "l1" }, commit_timestamp: "same" };
    emit(h, "leads", change);
    emit(h, "leads", change);
    emit(h, "calls", { eventType: "INSERT", errors: ["Error 401: Unauthorized"] });
    vi.advanceTimersByTime(300);
    expect(getLiveEvents().map((e) => e.table)).toEqual(["leads"]);
    expect(mutate).toHaveBeenCalledTimes(1);
  });

  it("after a dropped connection comes back it re-reads everything, to catch up on what was missed", () => {
    const h = fakeClient();
    const mutate = vi.fn();
    new RealtimeSync(h.client, mutate).start("b");
    h.status("SUBSCRIBED");
    vi.advanceTimersByTime(300);
    expect(mutate).not.toHaveBeenCalled(); // first connection: nothing to catch up on
    h.status("CHANNEL_ERROR");
    h.status("SUBSCRIBED");
    vi.advanceTimersByTime(300);
    expect(mutate).toHaveBeenCalledTimes(1);
    const matcher = mutate.mock.calls[0][0] as (k: unknown) => boolean;
    for (const paths of Object.values(TABLE_PATHS)) for (const p of paths) expect(matches(matcher, p)).toBe(true);
  });

  it("when the connection drops the screens are re-read at once so their polling switches to the short interval", () => {
    const h = fakeClient();
    const mutate = vi.fn();
    new RealtimeSync(h.client, mutate).start("b");
    h.status("SUBSCRIBED");
    h.status("CLOSED");
    vi.advanceTimersByTime(300);
    expect(mutate).toHaveBeenCalledTimes(1);
    h.status("CLOSED"); // already offline: no second refresh
    vi.advanceTimersByTime(300);
    expect(mutate).toHaveBeenCalledTimes(1);
  });

  it("polls rarely while live and often while it is not", () => {
    const h = fakeClient();
    new RealtimeSync(h.client, vi.fn()).start("b");
    expect(LIVE_REFRESH_MS()).toBe(5_000);
    h.status("SUBSCRIBED");
    expect(LIVE_REFRESH_MS()).toBe(20_000);
    h.status("CLOSED");
    expect(LIVE_REFRESH_MS()).toBe(5_000);
  });

  it("stop() closes the channel and cancels a pending refresh", () => {
    const h = fakeClient();
    const mutate = vi.fn();
    const sync = new RealtimeSync(h.client, mutate);
    sync.start("b");
    h.status("SUBSCRIBED");
    emit(h, "leads", { eventType: "INSERT", new: { id: "x" }, commit_timestamp: "t" });
    sync.stop();
    vi.advanceTimersByTime(1000);
    expect(mutate).not.toHaveBeenCalled();
    expect(h.removed).toHaveLength(1);
    expect(getLiveStatus()).toBe("connecting");
  });

  it("starting again for another business first closes the previous channel", () => {
    const h = fakeClient();
    const sync = new RealtimeSync(h.client, vi.fn());
    sync.start("a");
    sync.start("b");
    expect(h.removed).toHaveLength(1);
    expect(h.names).toEqual(["business:a", "business:b"]);
  });
});
