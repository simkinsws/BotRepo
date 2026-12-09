/* The page side of ONE complete Save (spec revision 3.3, 5.4 and 5.5; C-2). Pure classification plus ONE orchestration
   (runSave) over an injected I/O (SaveIo); no bridge call is made in this module: the real I/O is realBindings.ts, the
   preview's is preview/mockData.ts.

   - A reply's `detail` is JSON from the keys.save handler: {"outcome", ...}. `verified` is the handler's normal return
     (`ok: true`); `refused`, `not_saved` and `unverified` are raised as Rejected(<json>) and arrive as `ok: false` with
     their JSON and the command's id (5.4; msbot/ui/keys_commands.py keys_save). Python's refusals also carry a `code`
     (not used by the page) and, for the revision refusal, `stored_rev`.
   - "Nothing was written" is shown ONLY for a JSON `refused` / `not_saved`, the bridge's id-carrying pre-handler refusals
     (PRE_HANDLER_REFUSALS) and the page's own `too long` / `could not send` (never sent). Everything else (`failed: ...`,
     "no reply from the app", no reply at all, a reply that is not JSON or has another outcome) is UNKNOWN: the page says
     "Checking what is saved..." and the stored set (`keys.state`) decides (classifyRecheck).
   - `verified` carries the values RE-READ from the file. The page compares EVERY value with what it sent: rev ==
     next_rev(base_rev), attack key, HP potion key, HP level, all 103 items, layout, catalog. Never a count. Any
     difference = not confirmed.
   - A revision refusal (`refused` with a `stored_rev` other than the draft's `base_rev`) is checked first too: the page's
     own earlier save may have landed after an unanswered Save (5.5, MINOR-C).
   - `keys.save` and the follow-up `keys.state` wait at most SAVE_TIMEOUT_MS each. */
import { type KeyDraft, type StoredKeys, sameKeys } from "./characterKeys";
import { type Received, type SaveArgs, decodeItems, encodeItems } from "./wire";

/** `keys.save` and the follow-up `keys.state` wait at most this long (5.5: UI stalls of 1.1-2.4 s are a known open P0) */
export const SAVE_TIMEOUT_MS = 10_000;

/** the bridge reply (bridge/types.ts Reply), or null when none came within its time */
export type SaveReply = { ok: boolean; detail: string } | null;

/** The plain-text refusals that prove nothing was written (5.5): the bridge's pre-handler refusals that carry the
    command's id (command_bridge.py:196-213) and the page's own (bridge/core.ts:83, 91). C-2 pins this list against the
    bridge's texts. */
export const PRE_HANDLER_REFUSALS: readonly string[] = ["open a map first", "a question is open - answer it first", "too long", "could not send"];
export const PRE_HANDLER_PREFIX = "command not allowed: ";
export const isPreHandlerRefusal = (detail: string): boolean =>
  detail.startsWith(PRE_HANDLER_PREFIX) || PRE_HANDLER_REFUSALS.includes(detail);

/** the handler's detail for `verified` (5.4): the values re-read from the file */
export interface ReadBack {
  outcome: "verified";
  rev: number;
  layout: string;
  catalog: string;
  attack_key: string;
  hp_potion_key: string;
  hp_potion_pct: number;
  /** one catalog index per layout code, 0 = no item */
  items: number[];
  /** D-6 (a): true / false (msbot/character_keys.py _decide) */
  calibration_changed: boolean;
}

/** why the page checks what is saved: no reply, an unknown reply, or a revision refusal */
export type CheckWhy = "no_answer" | "unknown" | "revision";

export type SaveOutcome =
  | { kind: "verified"; rev: number; afterCheck?: boolean; earlier?: boolean }
  | { kind: "refused"; reason: string }
  /** `away`: found when the editor opened again with a kept draft (draftKeeper), not by a Save */
  | { kind: "changed_elsewhere"; rev: number | null; away?: boolean }
  | { kind: "not_saved"; reason: string }
  /** `unread`: the follow-up keys.state did not answer either, so the page could not show what is saved (MINOR-3) */
  | { kind: "unverified"; reason: string; unread?: boolean }
  | { kind: "check"; why: CheckWhy; storedRev?: number }
  | { kind: "unchanged" }
  | { kind: "changed" }
  | { kind: "silent" };

/** what the page sent: the draft as saved (without the items the next Save drops), its base revision, the received tables */
export interface SaveCtx { draft: KeyDraft; baseRev: number; received: Received }

/** The revision a save writes (5.3): after an unreadable file (-1) the new file is rev 1, never 0 ("none"). */
export const nextRev = (baseRev: number): number => Math.max(baseRev, 0) + 1;

/** A read-back reply's values compared with what was sent; returns the differing fields (empty = all equal). */
export function readBackMismatches(v: ReadBack, ctx: SaveCtx): string[] {
  const out: string[] = [];
  if (v.rev !== nextRev(ctx.baseRev)) out.push("revision");
  if (v.layout !== ctx.received.layout.version) out.push("layout");
  if (v.catalog !== ctx.received.catalog.version) out.push("catalog");
  if (v.attack_key !== ctx.draft.attack_key) out.push("attack key");
  if (v.hp_potion_key !== ctx.draft.hp_potion_key) out.push("HP potion key");
  if (v.hp_potion_pct !== ctx.draft.hp_potion_pct) out.push("HP potion level");
  const mine = encodeItems(ctx.draft.items, ctx.received);
  if (!mine.ok || !Array.isArray(v.items) || v.items.length !== mine.value.length || v.items.some((n, i) => n !== mine.value[i])) out.push("items");
  return out;
}

function parseDetail(detail: string): Record<string, unknown> | null {
  try {
    const v: unknown = JSON.parse(detail);
    return v && typeof v === "object" && !Array.isArray(v) ? v as Record<string, unknown> : null;
  } catch { return null; }
}

/** The outcome of a keys.save reply; `check` = the stored set decides (classifyRecheck). */
export function classifyReply(reply: SaveReply, ctx: SaveCtx): SaveOutcome {
  if (reply === null) return { kind: "check", why: "no_answer" };
  const d = parseDetail(reply.detail);
  const unknown: SaveOutcome = { kind: "check", why: "unknown" };
  if (!d || typeof d.outcome !== "string") return !reply.ok && isPreHandlerRefusal(reply.detail) ? { kind: "refused", reason: reply.detail } : unknown;
  const reason = typeof d.reason === "string" ? d.reason : "no reason given";
  switch (d.outcome) {
    case "refused":
      if (reply.ok) return unknown;
      if (typeof d.stored_rev === "number" && d.stored_rev !== ctx.baseRev) return { kind: "check", why: "revision", storedRev: d.stored_rev };
      return { kind: "refused", reason };
    case "not_saved": return reply.ok ? unknown : { kind: "not_saved", reason };
    case "unverified": return reply.ok ? unknown : { kind: "unverified", reason };
    case "verified": {
      if (!reply.ok) return unknown;
      const v = d as unknown as ReadBack;
      const diff = readBackMismatches(v, ctx);
      if (diff.length) return { kind: "unverified", reason: `the saved ${diff.join(", ")} differ from your keys` };
      return { kind: "verified", rev: v.rev };
    }
    default: return unknown;
  }
}

/** The stored set a `verified` read-back describes (the new baseline). A save changes neither first_from (after the
    first save) nor the calibration time, so both come from the set the draft started from. */
export function storedOf(v: ReadBack, received: Received, firstFrom: string | null, calibratedAt: number | null = null): StoredKeys | null {
  const items = decodeItems(v.items, received);
  if (!items.ok) return null;
  return { rev: v.rev, layout: v.layout, catalog: v.catalog, attack_key: v.attack_key, hp_potion_key: v.hp_potion_key,
    hp_potion_pct: v.hp_potion_pct, items: items.value, first_from: firstFrom, calibration_changed: v.calibration_changed === true, calibrated_at: calibratedAt };
}

/** The `keys.state` check (5.5): the stored set now decides an unknown reply, no reply or a revision refusal (null =
    no answer to the check either). */
export function classifyRecheck(state: StoredKeys | null, ctx: SaveCtx & { baseline: KeyDraft }, o: { why: CheckWhy; storedRev?: number }): SaveOutcome {
  if (!state) return { kind: "silent" };
  const landed = state.rev === nextRev(ctx.baseRev) && sameKeys(state, ctx.draft);
  if (o.why === "revision") {
    return landed && o.storedRev === nextRev(ctx.baseRev) ? { kind: "verified", rev: state.rev, afterCheck: true, earlier: true }
      : { kind: "changed_elsewhere", rev: state.rev };
  }
  if (landed) return { kind: "verified", rev: state.rev, afterCheck: true };
  if (state.rev === ctx.baseRev && sameKeys(state, ctx.baseline)) return { kind: "unchanged" };
  return { kind: "changed" };
}

export type Tone = "success" | "warning" | "danger" | "info";

export interface OutcomeText {
  tone: Tone;
  text: string;
  /** the one follow-up the page offers */
  action?: "load";
  /** what becomes the saved baseline: the confirmed draft, the stored set (the draft's differences stay unsaved), or
      nothing */
  baseline: "draft" | "stored" | "keep";
}

/** The words for an outcome (spec 5.4 "The user sees" and 5.5), in one place so the page and the tests agree. */
export function outcomeText(o: SaveOutcome): OutcomeText {
  switch (o.kind) {
    case "verified":
      return { tone: "success", baseline: "draft", text: o.earlier ? "Your earlier save did land (confirmed by reading it back)."
        : o.afterCheck ? "Saved (confirmed by reading it back)." : "Saved and confirmed for your character - used on every map." };
    case "refused": return { tone: "danger", baseline: "keep", text: `Not saved: ${o.reason}. Nothing was written.` };
    case "changed_elsewhere":
      return { tone: "warning", baseline: "keep", action: "load", text: o.away
        ? "The saved keys were changed in another place while this page was closed. Your unsaved changes are still here, but they were made on the older keys: load the saved keys before you save (this replaces your unsaved changes)."
        : "The keys were changed in another place. Nothing was written by this Save." };
    case "not_saved": return { tone: "danger", baseline: "keep", text: `Not saved: ${o.reason}. Your saved keys are unchanged.` };
    case "unverified":
      // without the re-read the page still shows the keys from before the Save: it must not claim to show what is saved
      if (o.unread) {
        return { tone: "warning", baseline: "keep",
          text: `The keys file was changed but could not be confirmed (${o.reason}), and what is saved now could not be read. Close this page and open it again to see your saved keys - check them before you start farming.` };
      }
      return { tone: "warning", baseline: "stored",
        text: `The keys file was changed but could not be confirmed (${o.reason}). Showing what is saved now - check it before you start farming.` };
    case "check": return { tone: "info", baseline: "keep", text: "Checking what is saved..." };
    case "unchanged": return { tone: "danger", baseline: "keep", text: "Not saved. Your saved keys are unchanged." };
    case "changed":
      return { tone: "warning", baseline: "stored", text: "The saved keys changed - showing what is saved. Your other changes are kept as unsaved changes." };
    case "silent":
      return { tone: "danger", baseline: "keep", text: "The bot does not answer. Nothing is confirmed; your changes are kept on this page." };
  }
}

// ------------------------------------------------------------------------------------------------ the whole Save
/** what one Save needs from the bot: `keys.save` and the `keys.state` re-read, each within its time (null = no answer) */
export interface SaveIo {
  save(args: SaveArgs, timeoutMs: number): Promise<SaveReply>;
  state(timeoutMs: number): Promise<StoredKeys | null>;
}

/** the end of one Save: its outcome and the stored set that becomes (part of) the baseline, if any */
export interface SaveResult { outcome: SaveOutcome; stored: StoredKeys | null }

/** ONE complete Save (5.4 / 5.5): keys.save with SAVE_TIMEOUT_MS; a `verified` reply is compared value by value; an
    `unverified` one shows the stored set; an unknown reply, no reply or a revision refusal first says "Checking what is
    saved..." (onChecking) and the `keys.state` re-read decides. Never a fixed delay, never a second keys.save. */
export async function runSave(args: SaveArgs, ctx: SaveCtx & { baseline: StoredKeys }, io: SaveIo, onChecking: () => void = () => {}): Promise<SaveResult> {
  const reply = await io.save(args, SAVE_TIMEOUT_MS);
  const outcome = classifyReply(reply, ctx);
  if (outcome.kind === "verified") {
    const v = JSON.parse(reply!.detail) as ReadBack;
    return { outcome, stored: storedOf(v, ctx.received, ctx.baseline.first_from, ctx.baseline.calibrated_at) };
  }
  if (outcome.kind === "unverified") {
    const now = await io.state(SAVE_TIMEOUT_MS);
    return now ? { outcome, stored: now } : { outcome: { ...outcome, unread: true }, stored: null };
  }
  if (outcome.kind !== "check") return { outcome, stored: null };
  onChecking();
  const now = await io.state(SAVE_TIMEOUT_MS);
  const after = classifyRecheck(now, ctx, outcome);
  return { outcome: after, stored: outcomeText(after).baseline === "keep" ? null : now };
}
