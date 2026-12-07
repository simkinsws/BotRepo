/* Bridge core, independent of the window and of React (unit-tested in tests/bridge.test.ts).
   - Hub: named channels Python pushes to. Each channel keeps its latest payload; subscribers get every push.
   - Commands: one console line "MSBOT_CMD {id, cmd, args}" per command, the reply matched by its id. */
import type { Reply } from "./types";

export type Listener = (payload: unknown) => void;

const CHANNEL_NAME = /^[a-z][a-z0-9_.-]{0,31}$/;
const MAX_CHANNELS = 64;                           // latest payloads kept (unknown channels included), never more

export interface Hub {
  /** Python -> page. Bad names are ignored; a failing subscriber never stops the others. */
  push(channel: unknown, payload: unknown): void;
  /** replay: call cb at once with the latest payload, if the channel has one. Returns the unsubscribe function. */
  subscribe(channel: string, cb: Listener, opts?: { replay?: boolean }): () => void;
  latest<T = unknown>(channel: string): T | undefined;
  /** Forget a channel's latest payload; subscribers are called with undefined. */
  clear(channel: string): void;
}

export function createHub(onError: (e: unknown) => void = () => {}): Hub {
  const latest = new Map<string, unknown>();
  const subs = new Map<string, Set<Listener>>();
  const deliver = (channel: string, payload: unknown) => {
    const s = subs.get(channel);
    if (!s) return;
    for (const cb of [...s]) {
      try { cb(payload); } catch (e) { onError(e); }
    }
  };
  return {
    push(channel, payload) {
      if (typeof channel !== "string" || !CHANNEL_NAME.test(channel)) return;
      if (latest.has(channel) || latest.size < MAX_CHANNELS) latest.set(channel, payload);
      deliver(channel, payload);
    },
    subscribe(channel, cb, opts) {
      let s = subs.get(channel);
      if (!s) { s = new Set(); subs.set(channel, s); }
      s.add(cb);
      if (opts?.replay && latest.has(channel)) {
        try { cb(latest.get(channel)); } catch (e) { onError(e); }
      }
      return () => { subs.get(channel)?.delete(cb); };
    },
    latest<T>(channel: string) { return latest.get(channel) as T | undefined; },
    clear(channel) {
      if (!latest.has(channel)) return;
      latest.delete(channel);
      deliver(channel, undefined);
    },
  };
}

/** Python passes objects; a JSON text is accepted too. */
export function parsePayload(payload: unknown): unknown {
  if (typeof payload !== "string") return payload;
  const t = payload.trim();
  if (!(t.startsWith("{") || t.startsWith("["))) return payload;
  try { return JSON.parse(t); } catch { return payload; }
}

export const CMD_PREFIX = "MSBOT_CMD ";
export const CMD_MAX_LEN = 2000;                   // the Python bridge refuses longer commands (without an id)
export const CMD_TIMEOUT_MS = 3000;

export interface Commands {
  send(cmd: string, args?: Record<string, unknown>, timeoutMs?: number): Promise<Reply>;
  /** window.__msbotReply: resolves the waiting command with the same id; anything else is ignored. */
  reply(r: unknown): void;
  pending(): number;
}

export function createCommands(write: (line: string) => void,
                               timers: { set: (f: () => void, ms: number) => unknown; clear: (t: unknown) => void } =
                                 { set: (f, ms) => setTimeout(f, ms), clear: (t) => clearTimeout(t as number) }): Commands {
  let next = 1;
  const waiting = new Map<number, (r: Reply) => void>();
  return {
    send(cmd, args = {}, timeoutMs = CMD_TIMEOUT_MS) {
      const id = next++;
      const body = JSON.stringify({ id, cmd, args });
      if (body.length > CMD_MAX_LEN) return Promise.resolve({ id, cmd, ok: false, detail: "too long" });
      return new Promise<Reply>((resolve) => {
        const t = timers.set(() => { waiting.delete(id); resolve({ id, cmd, ok: false, detail: "no reply from the app" }); }, timeoutMs);
        waiting.set(id, (r) => { timers.clear(t); resolve(r); });
        try {
          write(CMD_PREFIX + body);
        } catch {
          waiting.delete(id); timers.clear(t);
          resolve({ id, cmd, ok: false, detail: "could not send" });
        }
      });
    },
    reply(raw) {
      const r = parsePayload(raw) as Partial<Reply> | null;
      if (!r || typeof r !== "object" || typeof r.id !== "number") return;
      const done = waiting.get(r.id);
      if (!done) return;
      waiting.delete(r.id);
      done({ id: r.id, cmd: typeof r.cmd === "string" ? r.cmd : null, ok: r.ok === true,
             detail: typeof r.detail === "string" ? r.detail : "" });
    },
    pending: () => waiting.size,
  };
}
