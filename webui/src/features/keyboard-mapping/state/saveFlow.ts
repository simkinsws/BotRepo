/* The page side of ONE complete Save (spec revision 3, 5.4 and 5.5). PREVIEW: pure functions; the preview feeds them
   mock replies (preview/mockData.ts). No bridge call is made anywhere in this module.

   - A reply's `detail` is compact JSON from the keys.save handler: {"outcome", ...}. A plain-text detail is a bridge
     refusal (size, rate, phase, open prompt), which always happens before the handler: nothing was written.
   - `verified` / `saved_step_failed` carry the values RE-READ from the file. The page compares EVERY value with its draft:
     rev == base_rev + 1, attack key, HP potion key, HP level, the full items string (= the full item map), layout,
     catalog, and (for `verified`) session_attack_key == attack_key. Never a count. Any difference = not confirmed.
   - No answer within the bridge's time (null here): "No answer - checking what is saved..." and the stored set decides. */
import { type KeyDraft, type StoredKeys, keyText, sameKeys } from "./characterKeys";
import { type Received, decodeItems, encodeItems } from "./saveEncoding";

/** the bridge reply (bridge/types.ts Reply), or null when none came within its time */
export type SaveReply = { ok: boolean; detail: string } | null;

/** the handler's detail for `verified` / `saved_step_failed` (5.4) */
export interface ReadBack {
  outcome: "verified" | "saved_step_failed";
  rev: number;
  layout: string;
  catalog: string;
  attack_key: string;
  hp_potion_key: string;
  hp_potion_pct: number;
  items: string;
  session_attack_key: string;
  calibration_changed: string | null;
  step?: string;
}

export type SaveOutcome =
  | { kind: "verified"; rev: number; afterCheck?: boolean }
  | { kind: "step_failed"; rev: number; sessionKey: string; afterCheck?: boolean }
  | { kind: "refused"; reason: string }
  | { kind: "changed_elsewhere"; rev: number | null }
  | { kind: "not_saved"; reason: string }
  | { kind: "unverified"; reason: string }
  | { kind: "no_answer" }
  | { kind: "unchanged" }
  | { kind: "changed" }
  | { kind: "silent" };

export interface SaveCtx { draft: KeyDraft; baseRev: number; received: Received }

/** The revision a save writes. [I] Spec 5.4 says rev = base_rev + 1; for base_rev -1 (replacing an unreadable file)
    that would be 0, which `keys.state` uses for "no keys file", so this preview expects 1 there (open point for D-2). */
export const nextRev = (baseRev: number): number => (baseRev < 0 ? 1 : baseRev + 1);

/** A read-back reply's values compared with the draft; returns the differing fields (empty = all equal). */
export function readBackMismatches(v: ReadBack, ctx: SaveCtx, withSession: boolean): string[] {
  const out: string[] = [];
  if (v.rev !== nextRev(ctx.baseRev)) out.push("revision");
  if (v.layout !== ctx.received.layout.version) out.push("layout");
  if (v.catalog !== ctx.received.catalog.version) out.push("catalog");
  if (v.attack_key !== ctx.draft.attack_key) out.push("attack key");
  if (v.hp_potion_key !== ctx.draft.hp_potion_key) out.push("HP potion key");
  if (v.hp_potion_pct !== ctx.draft.hp_potion_pct) out.push("HP potion level");
  const mine = encodeItems(ctx.draft.items, ctx.received);
  if (!mine.ok || v.items !== mine.value) out.push("items");
  if (withSession && v.session_attack_key !== v.attack_key) out.push("session attack key");
  return out;
}

function parseDetail(detail: string): Record<string, unknown> | null {
  try {
    const v: unknown = JSON.parse(detail);
    return v && typeof v === "object" && !Array.isArray(v) ? v as Record<string, unknown> : null;
  } catch { return null; }
}

/** The outcome of a keys.save reply. */
export function classifyReply(reply: SaveReply, ctx: SaveCtx): SaveOutcome {
  if (reply === null) return { kind: "no_answer" };
  const d = parseDetail(reply.detail);
  if (!d || typeof d.outcome !== "string") {
    // a bridge-level refusal (plain text, before the handler): nothing was written
    return reply.ok ? { kind: "unverified", reason: "the reply could not be read" } : { kind: "refused", reason: reply.detail || "refused" };
  }
  const reason = typeof d.reason === "string" ? d.reason : "no reason given";
  switch (d.outcome) {
    case "refused":
      if (typeof d.stored_rev === "number" && d.stored_rev !== ctx.baseRev) return { kind: "changed_elsewhere", rev: d.stored_rev };
      return { kind: "refused", reason };
    case "not_saved": return { kind: "not_saved", reason };
    case "unverified": return { kind: "unverified", reason };
    case "verified":
    case "saved_step_failed": {
      if (!reply.ok) return { kind: "unverified", reason: "the reply contradicts itself" };
      const v = d as unknown as ReadBack;
      const step = d.outcome === "saved_step_failed";
      const diff = readBackMismatches(v, ctx, !step);
      if (diff.length) return { kind: "unverified", reason: `the saved ${diff.join(", ")} differ from your keys` };
      return step ? { kind: "step_failed", rev: v.rev, sessionKey: v.session_attack_key } : { kind: "verified", rev: v.rev };
    }
    default: return { kind: "unverified", reason: `unknown outcome ${String(d.outcome)}` };
  }
}

/** The stored set a read-back reply describes (the new baseline after `verified` / `saved_step_failed`). */
export function storedOf(v: ReadBack, received: Received, firstFrom: string | null): StoredKeys | null {
  const items = decodeItems(v.items, received);
  if (!items.ok) return null;
  return { rev: v.rev, layout: v.layout, catalog: v.catalog, attack_key: v.attack_key, hp_potion_key: v.hp_potion_key,
    hp_potion_pct: v.hp_potion_pct, items: items.value, first_from: firstFrom, session_attack_key: v.session_attack_key,
    calibration_changed: v.calibration_changed };
}

/** After no answer: the stored set (`keys.state`) decides (null = no answer to that either). */
export function classifyRecheck(state: StoredKeys | null, ctx: SaveCtx & { baseline: KeyDraft }): SaveOutcome {
  if (!state) return { kind: "silent" };
  if (state.rev === nextRev(ctx.baseRev) && sameKeys(state, ctx.draft)) {
    return state.session_attack_key === state.attack_key ? { kind: "verified", rev: state.rev, afterCheck: true }
      : { kind: "step_failed", rev: state.rev, sessionKey: state.session_attack_key, afterCheck: true };
  }
  if (state.rev === ctx.baseRev && sameKeys(state, ctx.baseline)) return { kind: "unchanged" };
  return { kind: "changed" };
}

export type Tone = "success" | "warning" | "danger" | "info";

export interface OutcomeText {
  tone: Tone;
  title: string;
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
      return o.afterCheck
        ? { tone: "success", baseline: "draft", title: "Saved", text: "Saved (confirmed by reading it back)." }
        : { tone: "success", baseline: "draft", title: "Saved and confirmed", text: "Saved and confirmed for your character - used on every map." };
    case "step_failed":
      return { tone: "warning", baseline: "draft", title: "Saved, one step failed",
        text: `Saved and confirmed. The bot's current attack key is still ${keyText(o.sessionKey)}, so Start will refuse until it matches: reopen the map or restart MS Farm Bot.` };
    case "refused":
      return { tone: "danger", baseline: "keep", title: "Not saved", text: `Not saved: ${o.reason}. Nothing was written.` };
    case "changed_elsewhere":
      return { tone: "warning", baseline: "keep", action: "load", title: "Changed elsewhere",
        text: "The keys were changed in another place. Nothing was written. Load the saved keys, then make your changes again." };
    case "not_saved":
      return { tone: "danger", baseline: "keep", title: "Not saved",
        text: `Not saved: the file could not be written (${o.reason}). Your saved keys are unchanged.` };
    case "unverified":
      return { tone: "warning", baseline: "stored", title: "Not confirmed",
        text: `The keys file was changed but could not be confirmed (${o.reason}). Showing what is saved now - check it before you start farming.` };
    case "no_answer":
      return { tone: "info", baseline: "keep", title: "No answer", text: "No answer - checking what is saved..." };
    case "unchanged":
      return { tone: "danger", baseline: "keep", title: "Not saved", text: "Not saved. Your saved keys are unchanged." };
    case "changed":
      return { tone: "warning", baseline: "stored", title: "Saved keys changed",
        text: "The saved keys changed - showing what is saved. Your other changes are kept as unsaved changes." };
    case "silent":
      return { tone: "danger", baseline: "keep", title: "No answer",
        text: "The bot does not answer. Nothing is confirmed; your changes are kept on this page." };
  }
}
