/* The unsaved draft across an unmount (review MAJOR-2, option (b)). Going to another screen in the sidebar unmounts the
   Keyboard Mapping editor and asks nothing there (an App-level leave question is an integration item), so the editor's
   host keeps the draft here, at module level, with the stored set it was made on, and opens with it again:
   - the stored set is unchanged (the same rev and the same keys): the draft comes back with its unsaved bar and diff;
   - the stored set changed meanwhile: the draft comes back on its old base, in the "changed in another place" state
     (Save blocked; "Load the saved keys" replaces the draft, by the user's choice). Never dropped, never applied;
   - the stored set now equals the draft (a save that landed after the page closed): nothing is unsaved.
   Nothing is kept once nothing is unsaved (a verified Save, Discard, "Load the saved keys"), and the wizard's "Continue
   without saving" clears it. ONE draft of the character's keys: the page and the wizard's Keys step share it (one of
   them is open at a time). Memory only: nothing is written to a file, and closing the app ends it. */
import { type KeyDraft, type StoredKeys, sameKeys } from "./characterKeys";
import { type KeysPageData, type KeysPageState, initialKeysState } from "./keysPage";
import type { Received } from "./wire";

/** the draft and the stored set it was made on */
export interface KeptDraft { base: StoredKeys; draft: KeyDraft }

export interface DraftKeeper {
  /** after every change of the draft, the stored set or the save state: keep the draft while it differs from the stored
      set, else nothing */
  note(s: Pick<KeysPageState, "saved" | "draft" | "save">): void;
  /** the editor's state when it opens on the stored set `now`: the kept draft restored, or the stored set as it is */
  open(page: KeysPageData, now: StoredKeys, received: Received): KeysPageState;
  /** forget the kept draft (the wizard's "Continue without saving") */
  clear(): void;
  /** what is kept (tests) */
  kept(): KeptDraft | null;
}

const copy = (d: KeyDraft): KeyDraft =>
  ({ attack_key: d.attack_key, hp_potion_key: d.hp_potion_key, hp_potion_pct: d.hp_potion_pct, items: { ...d.items } });

export function createDraftKeeper(): DraftKeeper {
  let kept: KeptDraft | null = null;
  return {
    note({ saved, draft, save }) {
      const verified = save.phase === "done" && save.outcome.kind === "verified";
      kept = verified || sameKeys(saved, draft) ? null : { base: saved, draft: copy(draft) };
    },
    open(page, now, received) {
      const start = initialKeysState(page, now, received);
      // nothing kept, or nothing unsaved any more (the stored set is the draft): the stored set as it is
      if (!kept || sameKeys(now, kept.draft)) return start;
      if (kept.base.rev === now.rev && sameKeys(kept.base, now)) return { ...start, draft: copy(kept.draft) };
      // changed meanwhile: the draft on the set it was made on, and the existing "changed in another place" state
      return { ...initialKeysState(page, kept.base, received), draft: copy(kept.draft),
        save: { phase: "done", outcome: { kind: "changed_elsewhere", rev: now.rev, away: true } } };
    },
    clear() { kept = null; },
    kept: () => kept,
  };
}

/** the app's one keeper (screens/keyboard.tsx) */
export const draftKeeper: DraftKeeper = createDraftKeeper();
