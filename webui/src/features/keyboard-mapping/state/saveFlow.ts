/* The page side of ONE complete Save (spec revision 2, 5.2, with the owner's corrections). PREVIEW: pure functions; the
   preview feeds them mock replies (preview/mockBackend.ts). No bridge call is made anywhere in this module.

   Rules:
   - "Saved" only when the reply echo equals the draft in EVERY value (roles and the full item map), for this
     character, at base_rev + 1. Never a count.
   - "Refused" = the backend wrote nothing: "Nothing was saved: <reason>".
   - "Saved with a warning" = committed and verified, a LATER step failed: say which step and what to do. Never
     "nothing written" in that case.
   - "No answer": check what is saved (a re-read) and report that result; never a fixed delay.
   - "Changed elsewhere" (another revision on disk): load the saved keys; no merge.
   - "Different character": the keys belong to / were saved for another character than the page shows. */
import { type CharacterKeySet, type CharacterRef, type KeyDraft, echoMismatches } from "./characterKeys";
import type { ItemCatalog } from "./itemCatalog";
import { type SaveEcho, setOfEcho } from "./saveEncoding";

export type SaveReply =
  | { ok: true; echo: SaveEcho; warning?: { step: string; todo: string } }
  | { ok: false; code: "refused" | "stale" | "character"; reason: string; rev?: number; label?: string }
  | null;                                                                     // no answer within the bridge's time

export type SaveOutcome =
  | { kind: "saved"; rev: number; afterCheck?: boolean }
  | { kind: "warning"; rev: number; step: string; todo: string }
  | { kind: "refused"; reason: string }
  | { kind: "no_answer" }
  | { kind: "not_saved"; reason: string }
  | { kind: "stale"; rev: number | null }
  | { kind: "character"; label: string; written: boolean }
  | { kind: "mismatch"; fields: string[] };

export interface SaveCtx { draft: KeyDraft; baseRev: number; character: CharacterRef; catalog: ItemCatalog }

/** The outcome of a keys.save reply. An "ok" reply is checked value by value before it may count as saved. */
export function classifyReply(reply: SaveReply, ctx: SaveCtx): SaveOutcome {
  if (reply === null) return { kind: "no_answer" };
  if (!reply.ok) {
    if (reply.code === "stale") return { kind: "stale", rev: reply.rev ?? null };
    if (reply.code === "character") return { kind: "character", label: reply.label ?? "another character", written: false };
    return { kind: "refused", reason: reply.reason };
  }
  const set = setOfEcho(reply.echo, ctx.catalog);
  if (!set.ok) return { kind: "mismatch", fields: [`the reply could not be read (${set.error})`] };
  if (set.value.character.fp !== ctx.character.fp) return { kind: "character", label: set.value.character.label, written: true };
  const diff = echoMismatches(set.value, ctx.draft, { character: ctx.character, rev: ctx.baseRev + 1 });
  if (diff.length) return { kind: "mismatch", fields: diff };
  if (reply.warning) return { kind: "warning", rev: set.value.rev, step: reply.warning.step, todo: reply.warning.todo };
  return { kind: "saved", rev: set.value.rev };
}

/** After "no answer": the re-read key set decides (null = it could not be read either). */
export function classifyRecheck(state: CharacterKeySet | null, ctx: SaveCtx): SaveOutcome {
  if (!state) return { kind: "not_saved", reason: "The bot did not answer, and the saved keys could not be read." };
  if (state.character.fp !== ctx.character.fp) return { kind: "character", label: state.character.label, written: false };
  if (state.rev === ctx.baseRev) return { kind: "not_saved", reason: "The bot did not save these keys." };
  if (state.rev === ctx.baseRev + 1 && echoMismatches(state, ctx.draft, { character: ctx.character, rev: ctx.baseRev + 1 }).length === 0) {
    return { kind: "saved", rev: state.rev, afterCheck: true };
  }
  return { kind: "stale", rev: state.rev };
}

export type Tone = "success" | "warning" | "danger" | "info";

export interface OutcomeText {
  tone: Tone;
  title: string;
  text: string;
  /** the one follow-up the page offers */
  action?: "load";
  /** the draft becomes the saved baseline */
  commit: boolean;
}

/** The words for an outcome (one place, so the page and the tests agree). */
export function outcomeText(o: SaveOutcome): OutcomeText {
  switch (o.kind) {
    case "saved":
      return { tone: "success", commit: true, title: "Saved",
        text: `Saved for your character, used on every map (revision ${o.rev}).${o.afterCheck ? " Confirmed by reading the saved keys again." : ""}` };
    case "warning":
      return { tone: "warning", commit: true, title: "Saved, with a warning",
        text: `Your keys are saved and checked (revision ${o.rev}). A later step failed: ${o.step}. ${o.todo}` };
    case "refused":
      return { tone: "danger", commit: false, title: "Not saved", text: `Nothing was saved: ${o.reason}` };
    case "no_answer":
      return { tone: "info", commit: false, title: "No answer", text: "No answer from the bot. Checking what is saved…" };
    case "not_saved":
      return { tone: "danger", commit: false, title: "Not saved", text: `${o.reason} Your changes are still here: save again.` };
    case "stale":
      return { tone: "warning", commit: false, action: "load", title: "Changed elsewhere",
        text: `Nothing was saved: the keys were changed in another place${o.rev !== null ? ` (revision ${o.rev})` : ""} after this page loaded them. Load the saved keys, then make your changes again.` };
    case "character":
      return o.written
        ? { tone: "danger", commit: false, action: "load", title: "Saved for another character",
          text: `The bot saved these keys for another character (${o.label}), not for the character this page shows. Check Settings › Character before you start, then load the saved keys.` }
        : { tone: "danger", commit: false, action: "load", title: "Different character",
          text: `Nothing was saved: the saved keys belong to another character (${o.label}). Check Settings › Character, then load the saved keys.` };
    case "mismatch":
      return { tone: "danger", commit: false, action: "load", title: "Not confirmed",
        text: `The bot's reply does not match your keys (${o.fields.join(", ")}). Load the saved keys to see what is saved.` };
  }
}
