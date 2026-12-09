/* The import dialog's exchange with the bot (spec revision 3.3, 9.1 / 9.2; C-7 contract "Page"), kept outside React so
   the tests drive it without a DOM. KeysPageProvider (keysPageStore.tsx) creates one per backend and calls it from its
   effects:
   - picture(source): "Use the game window now" / "Open a screenshot file...". The result reaches the reducer only while
     it is the dialog's current request. A result that comes after the dialog closed, after the editor left or after a
     newer request is not shown; if it is a picture and this editor's dialog is not open, the bot is told to drop it.
   - open(isOpen): after every render. The dialog closed (Cancel, Apply, its own close button or Escape) -> drop(), once.
   - listen(): the bot's `cleared` -> the reducer (import/cleared). Returns the unsubscribe (the effect's cleanup).
   - left(): the editor unmounts. Its dialog was open -> drop(); a request still waiting becomes stale.
   Nothing here decides what the bot does: a refusal comes from the bot, and Apply changes the draft only. */
import type { ImportSource, KeysAction, KeysBackend, KeysPageState, PictureResult } from "./keysPage";

/** a backend promise that failed (the bridge never throws; this is the fallback text) */
export const NO_ANSWER = "the bot did not answer";

export interface ImportFlow {
  picture(source: ImportSource): void;
  open(isOpen: boolean): void;
  listen(): () => void;
  left(): void;
}

export function createImportFlow(backend: KeysBackend, dispatch: (a: KeysAction) => void, current: () => KeysPageState): ImportFlow {
  /** the current request; every other one is stale */
  let request = 0;
  /** this editor's import dialog is open (as last told by open()) */
  let isOpen = false;
  const result = (mine: number, source: ImportSource, r: PictureResult) => {
    if (mine !== request) {
      // stale: not shown. The bot holds that picture; with no dialog of this editor open nothing would ever drop it.
      if (r.ok && !isOpen) backend.drop();
      return;
    }
    if (r.ok) {
      dispatch({ type: "import/picture", source, label: r.label, image: r.image, width: r.width, height: r.height,
        // suggestions only where the page offers them (Level 2, 9.3; not in this version)
        cells: current().page.suggestions ? r.cells : null, notice: r.notice });
    } else if ("cancelled" in r) dispatch({ type: "import/idle" });
    else dispatch({ type: "import/error", source, error: r.error });
  };
  return {
    picture(source) {
      const mine = ++request;
      dispatch({ type: "import/busy", source });
      void (source === "game" ? backend.capture() : backend.importFile()).then(
        (r) => result(mine, source, r),
        () => result(mine, source, { ok: false, error: NO_ANSWER }));
    },
    open(now) {
      if (isOpen && !now) { request++; backend.drop(); }
      isOpen = now;
    },
    listen() {
      return backend.cleared((reason) => dispatch({ type: "import/cleared", reason }));
    },
    left() {
      request++;
      if (isOpen) { isOpen = false; backend.drop(); }
    },
  };
}
