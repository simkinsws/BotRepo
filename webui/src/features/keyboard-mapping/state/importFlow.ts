/* The import dialog's exchange with the bot (spec revision 3.3, 9.1 / 9.2; C-7 contract "Page"), kept outside React so
   the tests drive it without a DOM. KeysPageProvider (keysPageStore.tsx) creates one per backend and calls it from its
   effects:
   - picture(source): "Use the game window now" (INV-67: the only source). The result reaches the reducer only while
     it is the dialog's current request. A result that comes after the dialog closed, after the editor left or after a
     newer request is not shown; if it is a picture and this editor's dialog is not open, the bot is told to drop it.
     C-9: when the page and the picture both offer suggestions and the backend can scan, the dialog stays busy
     ("scan") until keys.scan answers: its cells -> the review, else Level 1 with the bot's notice. Nothing is applied.
   - open(isOpen): after every render. The dialog closed (Cancel, Apply, its own close button or Escape) -> drop(), once.
   - listen(): the bot's `cleared` -> the reducer (import/cleared). Returns the unsubscribe (the effect's cleanup).
   - left(): the editor unmounts. Its dialog was open -> drop(); a request still waiting becomes stale.
   Nothing here decides what the bot does: a refusal comes from the bot, and Apply changes the draft only. */
import type { ImportSource, KeysAction, KeysBackend, KeysPageState, PictureResult } from "./keysPage";
import type { ScanCell } from "./keysImport";

/** a backend promise that failed (the bridge never throws; this is the fallback text) */
export const NO_ANSWER = "the bot did not answer";
/** Level 1 without a scan where the picture itself came without a notice (the page or the backend offers no
    suggestions although the bot's picture did): the bot's own Level 1 text (msbot/ui/keys_commands.py NOTICE) */
export const NO_SUGGESTIONS = "Automatic suggestions are not available yet. Choose each key's item yourself while you look at the picture.";
/** Level 1 after a scan that gave no answer the page can use (msbot/ui/keys_commands.py SCAN_NOTICES "failed") */
export const SCAN_FAILED = "Automatic suggestions could not be made for this picture. Choose each key's item yourself while you look at the picture.";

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
    if (!r.ok) { dispatch({ type: "import/error", source, error: r.error }); return; }
    const show = (cells: ScanCell[] | null, notice: string | null) => dispatch({ type: "import/picture", source,
      label: r.label, image: r.image, width: r.width, height: r.height, cells, notice });
    if (!(r.suggestions && current().page.suggestions && backend.scan)) { show(null, r.notice ?? NO_SUGGESTIONS); return; }
    // C-9: the held picture is scanned; the answer counts only while this request is current and the dialog waits for it
    dispatch({ type: "import/scanning" });
    const scanned = (cells: ScanCell[] | null, notice: string | null) => {
      if (mine === request && current().importing?.busy === "scan") show(cells, notice);
    };
    void backend.scan().then((o) => (o.ok ? scanned(o.cells, null) : scanned(null, o.notice)), () => scanned(null, SCAN_FAILED));
  };
  return {
    picture(source) {
      const mine = ++request;
      dispatch({ type: "import/busy", source });
      void backend.capture().then(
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
