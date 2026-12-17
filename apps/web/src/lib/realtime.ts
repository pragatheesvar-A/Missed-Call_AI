/**
 * Live updates. The browser subscribes, with the signed-in member's own session, to changes of the tables the
 * dashboard shows. Supabase Realtime checks every change against that member's row-level-security policies
 * before sending it, so a member only ever receives their own business's rows (tested against the real service
 * with two businesses). The `business_id` filter below only narrows the stream; it is not the security.
 *
 * An event never carries the screen's data: it only says "this changed", and the screens re-read the API (which
 * applies the full authorisation again). That keeps one source of truth, makes duplicate or reordered events
 * harmless, and means a missed event is repaired by the next read.
 */

export type LiveStatus = "connecting" | "live" | "offline";

export interface LiveEvent {
  id: string;
  table: string;
  type: "INSERT" | "UPDATE" | "DELETE";
  at: number;
}

/** Which cached API reads a change to a table makes stale (SWR keys start with the API path). */
export const TABLE_PATHS: Record<string, string[]> = {
  leads: ["/leads", "/dashboard", "/insights", "/voice"],
  conversations: ["/conversations", "/dashboard", "/insights", "/voice"],
  messages: ["/conversations", "/dashboard", "/voice"],
  appointments: ["/appointments", "/insights", "/dashboard", "/voice"],
  notifications: ["/notifications"],
  calls: ["/calls", "/dashboard", "/insights", "/voice"],
  subscriptions: ["/billing"],
  usage_counters: ["/billing"],
};
export const LIVE_TABLES = Object.keys(TABLE_PATHS);

const FLUSH_MS = 200; // one refresh for a burst of events
const MAX_SEEN = 500;
const MAX_EVENTS = 40;

type Listener = () => void;
const listeners = new Set<Listener>();
let status: LiveStatus = "connecting";
let events: LiveEvent[] = [];
const emit = () => listeners.forEach((l) => l());

export const subscribeToLive = (listener: Listener) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
export const getLiveStatus = (): LiveStatus => status;
export const getLiveEvents = (): LiveEvent[] => events;
export function resetLiveStore(): void {
  status = "connecting";
  events = [];
  emit();
}

/**
 * How often the screens also poll, as a safety net: every 20 s while the live stream works, every 5 s while it does not.
 * (A timer already running keeps its old length until it fires, so the live value is kept short: the worst case after a
 * drop is 20 s of polling delay, and re-reading everything at the moment of the drop starts the fast cycle at once.)
 */
export const LIVE_REFRESH_MS = (): number => (status === "live" ? 20_000 : 5_000);

interface Change {
  eventType: "INSERT" | "UPDATE" | "DELETE";
  commit_timestamp?: string;
  new?: { id?: string } | null;
  old?: { id?: string } | null;
  errors?: unknown;
}
type Mutate = (matcher: (key: unknown) => boolean) => unknown;
interface ChannelLike {
  on(type: "postgres_changes", filter: Record<string, unknown>, callback: (change: Change) => void): ChannelLike;
  subscribe(callback: (status: string) => void): ChannelLike;
}
export interface RealtimeClient {
  channel(name: string): ChannelLike;
  removeChannel(channel: ChannelLike): unknown;
}

export class RealtimeSync {
  private channel: ChannelLike | null = null;
  private seen = new Set<string>();
  private order: string[] = [];
  private pending = new Set<string>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private wasLive = false;

  constructor(
    private readonly client: RealtimeClient,
    private readonly mutate: Mutate,
    private readonly now: () => number = Date.now,
  ) {}

  start(businessId: string): void {
    this.stop();
    status = "connecting";
    emit();
    let channel = this.client.channel(`business:${businessId}`);
    for (const table of LIVE_TABLES) {
      channel = channel.on("postgres_changes", { event: "*", schema: "public", table, filter: `business_id=eq.${businessId}` }, (change) =>
        this.onChange(table, change),
      );
    }
    this.channel = channel.subscribe((s) => this.onStatus(s));
  }

  stop(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.pending.clear();
    if (this.channel) this.client.removeChannel(this.channel);
    this.channel = null;
    this.wasLive = false;
    status = "connecting";
    emit();
  }

  private onStatus(s: string): void {
    if (s === "SUBSCRIBED") {
      const reconnected = !this.wasLive && status === "offline";
      this.wasLive = true;
      status = "live";
      emit();
      // Events that happened while the connection was down were never delivered: read everything again.
      if (reconnected) this.refresh(Object.values(TABLE_PATHS).flat());
    } else if (s === "CHANNEL_ERROR" || s === "TIMED_OUT" || s === "CLOSED") {
      const dropped = this.wasLive;
      this.wasLive = false;
      status = "offline";
      emit();
      // Screens that were polling once a minute must start polling quickly NOW: re-reading them restarts
      // their timers, which then follow the short interval.
      if (dropped) this.refresh(Object.values(TABLE_PATHS).flat());
    }
  }

  private onChange(table: string, change: Change): void {
    if (change.errors) return; // the service refused this row to us: nothing to show
    const id = change.new?.id ?? change.old?.id ?? "";
    const key = `${table}:${change.eventType}:${id}:${change.commit_timestamp ?? ""}`;
    if (this.seen.has(key)) return; // delivered twice
    this.seen.add(key);
    this.order.push(key);
    if (this.order.length > MAX_SEEN) this.seen.delete(this.order.shift() as string);

    events = [{ id: key, table, type: change.eventType, at: this.now() }, ...events].slice(0, MAX_EVENTS);
    emit();
    this.refresh(TABLE_PATHS[table] ?? []);
  }

  private refresh(paths: string[]): void {
    paths.forEach((p) => this.pending.add(p));
    if (this.timer) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      const prefixes = [...this.pending];
      this.pending.clear();
      this.mutate((key) => Array.isArray(key) && typeof key[0] === "string" && prefixes.some((p) => (key[0] as string).startsWith(p)));
    }, FLUSH_MS);
  }
}
