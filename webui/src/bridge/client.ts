/* The page's bridge to the app (contract v1). Installed when this module loads - BEFORE React renders - because Python
   may push as soon as the page has loaded (the first snapshot, the one-time map picture, a prompt).

   Python -> page (runJavaScript):
     window.__msbotPush(channel, payload)    generic. v1 channels: "app", "prompt", "prompt_closed", "notify".
                                             Unknown channels are kept for subscribe() and otherwise ignored.
     window.__msbotSnapshot(snapshot)        status, ~4-10 per second (heartbeat at least once per second)
     window.__msbotMap(picture | null)       the current map picture, once per map
     window.__msbotPages(pages)              the other screens' data, on change, at most once per second
     window.__msbotReply(reply)              the reply to one command (matched by id)
     window.__msbotCatalogMap(picture)       a catalog map preview (after map.preview)
     window.__msbotLogHistory(lines)         the full log (after logs.history)
   Page -> Python: one console line "MSBOT_CMD {id, cmd, args}" per command (send()). The app decides what is
   allowed; a refusal comes back as {ok: false, detail}. No safety decision is made in the page. */
import { createCommands, createHub, parsePayload } from "./core";
import { normalizeApp, normalizeNotify, normalizePrompt, normalizePromptClosed } from "./contract";
import { PromptQueue, type Entry } from "./prompts";
import { ToastStore } from "./toasts";
import type { Reply } from "./types";

export const CH = {
  // contract v1 (window.__msbotPush)
  app: "app", prompt: "prompt", promptClosed: "prompt_closed", notify: "notify",
  // the older entry points, kept working; stored as channels of their own
  snapshot: "snapshot", mapPreview: "map_preview", pages: "pages", catalogMap: "catalog_map", logHistory: "log_history",
} as const;

/* channels whose data belongs to the open map: forgotten when the app goes back to the map chooser */
const MAP_STATE = [CH.snapshot, CH.mapPreview, CH.pages, CH.catalogMap, CH.logHistory];

export const hub = createHub((e) => console.error("msbot bridge: a subscriber failed", e));
const commands = createCommands((line) => console.log(line));
export const prompts = new PromptQueue();
export const toasts = new ToastStore();

/** Send one command; resolves with the app's reply ({ok: false, detail: "no reply from the app"} after 3 s, or after
    `timeoutMs` when given: Keyboard Mapping's keys.save waits 10 s). */
export const send = (cmd: string, args: Record<string, unknown> = {}, timeoutMs?: number): Promise<Reply> => commands.send(cmd, args, timeoutMs);

/** subscribe(channel, cb) for screens added later (e.g. "calib", "monster"). replay: get the latest payload at once. */
export const subscribe = (channel: string, cb: (payload: unknown) => void, opts?: { replay?: boolean }) =>
  hub.subscribe(channel, cb, opts);

function push(channel: unknown, raw: unknown) {
  if (typeof channel !== "string") return;
  const payload = parsePayload(raw);
  if (channel === CH.snapshot) {
    if (typeof payload !== "object" || payload === null) return;
    hub.push(channel, { ...(payload as object), recv: Date.now() });
    return;
  }
  if (channel === CH.app) {
    const app = normalizeApp(payload);
    if (!app) { console.warn("msbot bridge: app payload not understood"); return; }
    if (app.phase === "choose_map") MAP_STATE.forEach((c) => hub.clear(c));
    hub.push(channel, app);
    return;
  }
  hub.push(channel, payload);
}

const w = window as unknown as Record<string, unknown>;
w.__msbotPush = (channel: unknown, payload: unknown) => push(channel, payload);
w.__msbotSnapshot = (s: unknown) => push(CH.snapshot, s);
w.__msbotMap = (m: unknown) => push(CH.mapPreview, m ?? null);
w.__msbotPages = (x: unknown) => push(CH.pages, x);
w.__msbotReply = (r: unknown) => commands.reply(r);
w.__msbotCatalogMap = (m: unknown) => push(CH.catalogMap, m);
w.__msbotLogHistory = (lines: unknown) => push(CH.logHistory, lines);
w.__msbotPaint = [];                       // latency records [seq, built, received, painted, changed] (measurements)

hub.subscribe(CH.prompt, (p) => {
  const n = normalizePrompt(p);
  if (!n) console.warn("msbot bridge: prompt not understood");
  else if (!prompts.add(n)) console.warn("msbot bridge: too many open prompts, one was not shown", n.id);
});
hub.subscribe(CH.promptClosed, (c) => { const n = normalizePromptClosed(c); if (n) prompts.close(n.id); });
hub.subscribe(CH.notify, (x) => { const n = normalizeNotify(x); if (n) toasts.add(n); });

/** The user's answer to the shown prompt. Python prompts: prompt.answer; the modal closes when the app accepts it (or
    on prompt_closed). A refused answer stays open with the app's reason. */
export async function answerPrompt(e: Entry, key: string | null, text?: string) {
  if (e.local) { prompts.close(e.prompt.id, true); e.local(key, text); return; }
  if (e.busy) return;
  prompts.mark(e.prompt.id, true, null);
  const args: Record<string, unknown> = { id: e.prompt.id, key };
  if (text !== undefined) args.text = text;
  const r = await send("prompt.answer", args);
  if (r.ok) prompts.close(e.prompt.id);
  else prompts.mark(e.prompt.id, false, r.detail || "refused by the app");
}

let localSeq = 0;
/** The page's own confirmation (same modal, same queue), e.g. before clearing edges. Never sent to Python.
    The confirm button is never focused first. */
export function confirmLocal(o: { title: string; text: string; confirm: string; destructive?: boolean; cancel?: string }): Promise<boolean> {
  return new Promise((resolve) => {
    const ok = prompts.add({
      id: `page-${++localSeq}`, kind: "confirm", title: o.title, text: o.text, default_key: "cancel", input: null, timeout_s: null,
      buttons: [{ key: "cancel", label: o.cancel ?? "Cancel", role: "cancel" },
                { key: "ok", label: o.confirm, role: o.destructive ? "destructive" : "primary" }],
    }, (key) => resolve(key === "ok"));
    if (!ok) resolve(false);
  });
}

/** Send a command and show a toast when the app refuses it (or does not answer). */
export async function act(label: string, cmd: string, args?: Record<string, unknown>): Promise<Reply> {
  const r = await send(cmd, args);
  if (!r.ok) toasts.add({ level: "warning", title: `${label}: not done`, text: r.detail || "refused by the app" });
  return r;
}
