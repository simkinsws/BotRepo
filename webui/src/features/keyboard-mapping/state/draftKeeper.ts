/* The unsaved draft across an unmount (review MAJOR-2, option (b)). Going to another screen in the sidebar unmounts the
   Keyboard Mapping editor and asks nothing there (an App-level leave question is an integration item), so the editor's
   host keeps the draft here, at module level, with the stored set it was made on, and opens with it again:
   - the stored set is unchanged (the same rev and the same keys): the draft comes back with its unsaved bar and diff;
   - the stored set changed meanwhile: the draft comes back on its old base, in the "changed in another place" state
     (Save blocked; "Load the saved keys" replaces the draft, by the user's choice). Never dropped, never applied;
   - the stored set now equals the draft (a save that landed after the page closed): nothing is unsaved.
   Each editor (the page, the wizard's Keys step; both can be open at once, the wizard over the page) keeps or drops
   only its OWN draft (review N-1): it notes its state on every change and once more when it unmounts; a draft that
   equals its stored set (a verified Save, Discard, "Load the saved keys") clears only that editor's entry; "Continue
   without saving" drops only the wizard editor's draft (drop), so a draft still shown on the page under the wizard
   survives and is kept when the page unmounts. ONE entry: the last editor to note wins. Memory only: nothing is
   written to a file, and closing the app ends it. */
import { type KeyDraft, type StoredKeys, keptDraft, sameKeys } from "./characterKeys";
import { type KeysPageData, type KeysPageState, initialKeysState } from "./keysPage";
import type { Received } from "./wire";

/** one editor (its identity); `left`: it was left without saving (drop), so its unmount keeps nothing */
export interface DraftOwner { left: boolean }
export const newOwner = (): DraftOwner => ({ left: false });

/** the draft, the stored set it was made on and the editor that noted it */
export interface KeptDraft { owner: DraftOwner; base: StoredKeys; draft: KeyDraft }

export interface DraftKeeper {
  /** after every change of an editor's draft, stored set or save state: keep its draft while it differs from the stored
      set; else drop that editor's own entry (never another editor's) */
  note(owner: DraftOwner, s: Pick<KeysPageState, "saved" | "draft" | "save">): void;
  /** the editor unmounts: its last state is noted, unless it was left without saving */
  closed(owner: DraftOwner, s: Pick<KeysPageState, "saved" | "draft" | "save">): void;
  /** the editor is left without saving (the wizard's "Continue without saving"): its own draft is dropped */
  drop(owner: DraftOwner): void;
  /** the editor's state when it opens on the stored set `now`: the kept draft restored, or the stored set as it is */
  open(page: KeysPageData, now: StoredKeys, received: Received): KeysPageState;
  /** what is kept (tests) */
  kept(): KeptDraft | null;
}

const copy = (d: KeyDraft): KeyDraft =>
  ({ attack_key: d.attack_key, hp_potion_key: d.hp_potion_key, hp_potion_pct: d.hp_potion_pct, items: { ...d.items } });

export function createDraftKeeper(): DraftKeeper {
  let kept: KeptDraft | null = null;
  const note: DraftKeeper["note"] = (owner, { saved, draft, save }) => {
    owner.left = false;
    const verified = save.phase === "done" && save.outcome.kind === "verified";
    if (!verified && !sameKeys(saved, draft)) kept = { owner, base: saved, draft: copy(draft) };
    else if (kept?.owner === owner) kept = null;
  };
  return {
    note,
    closed(owner, s) { if (!owner.left) note(owner, s); },
    drop(owner) {
      owner.left = true;
      if (kept?.owner === owner) kept = null;
    },
    open(page, now, received) {
      const start = initialKeysState(page, now, received);
      // nothing kept, or nothing unsaved any more: the stored set is what that draft's Save writes (the items that are no
      // longer available dropped, as the Save drops them; N-4)
      if (!kept || sameKeys(now, keptDraft(kept.draft, received.catalog))) return start;
      if (kept.base.rev === now.rev && sameKeys(kept.base, now)) return { ...start, draft: copy(kept.draft) };
      // changed meanwhile: the draft on the set it was made on, and the existing "changed in another place" state
      return { ...initialKeysState(page, kept.base, received), draft: copy(kept.draft),
        save: { phase: "done", outcome: { kind: "changed_elsewhere", rev: now.rev, away: true } } };
    },
    kept: () => kept,
  };
}

/** the app's one keeper (screens/keyboard.tsx) */
export const draftKeeper: DraftKeeper = createDraftKeeper();
