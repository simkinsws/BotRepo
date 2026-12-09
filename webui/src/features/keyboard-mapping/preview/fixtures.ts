/* PREVIEW ONLY: the named preview states of spec revision 3.3, 7.7 (page, save, import), plus the item picker, the
   role-key dialog and the wizard's Keys step. Each state is built from the mock data through the page's own reducer and
   the same save classification the page uses, so a preview shows what the page would show. URL: ?state=<name>
   (optional &save=<mock reply> and &file=<mock picture> for the interactive Save and import). `save-earlier-landed`
   (5.5's revision refusal whose check finds the page's own earlier save) is an addition beyond 7.7's list. */
import { keptDraft } from "../state/characterKeys";
import { type KeysAction, type KeysPageState, initialKeysState, keysReducer } from "../state/keysPage";
import { buildSaveArgs } from "../state/wire";
import { type ReadBack, classifyRecheck, classifyReply, outcomeText, storedOf } from "../state/saveKeys";
import * as M from "./mockData";

export const PAGE_STATES = ["loading", "no-character-profile", "per-map-keys", "saved-character", "calibration-changed", "keys-unreadable",
  "items-unreadable", "running", "unsaved", "role-conflict", "advisory-skill-on-attack", "item-no-longer-available", "other-client-item",
  "capability-off", "no-map"] as const;
export const SAVE_STATES = ["saving", "save-verified", "save-unverified", "save-refused", "save-not-saved", "save-checking",
  "save-no-answer", "changed-elsewhere", "save-earlier-landed"] as const;
export const IMPORT_STATES = ["import-source", "import-game-not-connected", "import-file-refused", "import-level1", "import-review",
  "import-suggestions-unavailable"] as const;
export const EXTRA_STATES = ["item-picker", "role-key-dialog", "wizard-keys", "wizard-next-unsaved"] as const;
export const PREVIEW_STATES = [...PAGE_STATES, ...SAVE_STATES, ...IMPORT_STATES, ...EXTRA_STATES] as const;
export type PreviewStateName = (typeof PREVIEW_STATES)[number];

export interface PreviewFixture {
  name: PreviewStateName;
  state: KeysPageState;
  view: "page" | "wizard";
  /** the wizard's "Next" question is open */
  confirmNext: boolean;
  save: M.MockSave;
  file: M.MockPicture;
}

const run = (s: KeysPageState, ...actions: KeysAction[]): KeysPageState => actions.reduce(keysReducer, s);
const start = (page = M.MOCK_PAGE, stored = M.MOCK_SAVED) => initialKeysState(page, stored, M.MOCK_RECEIVED);
/** the "unsaved" example as the user makes it: White Potion on 1, X cleared, the HP level 50 -> 40 */
const UNSAVED: KeysAction[] = [
  { type: "item", target: "draft", code: "Digit1", id: "white_potion" },
  { type: "item", target: "draft", code: "KeyX", id: null },
  { type: "hp/pct", value: 40 },
  { type: "select", code: "Digit1" },
];

/** the page after Save of the unsaved example, with one mock reply, through the page's own classification and (for an
    unknown reply, no reply or a revision refusal) its `keys.state` check; `checking` stops while the check runs */
function afterSave(mode: M.MockSave, checking = false): KeysPageState {
  const s = run(start(), ...UNSAVED);
  const sent = keptDraft(s.draft, s.received.catalog);
  const args = buildSaveArgs(sent, s.saved.rev, s.received);
  if (!args.ok) throw new Error(args.error);
  const r = M.mockReply(args.value, mode, s.saved);
  const saving = keysReducer(s, { type: "save/start" });
  const ctx = { draft: sent, baseRev: s.saved.rev, received: s.received, baseline: s.saved };
  const outcome = classifyReply(r.reply, ctx);
  if (outcome.kind === "verified") {
    const stored = storedOf(JSON.parse(r.reply!.detail) as ReadBack, s.received, s.saved.first_from, s.saved.calibrated_at);
    return keysReducer(saving, { type: "save/done", outcome, stored });
  }
  if (outcome.kind === "unverified") return keysReducer(saving, { type: "save/done", outcome, stored: r.after });
  if (outcome.kind !== "check") return keysReducer(saving, { type: "save/done", outcome });
  const check = keysReducer(saving, { type: "save/checking" });
  if (checking) return check;
  const after = classifyRecheck(r.after, ctx, outcome);
  return keysReducer(check, { type: "save/done", outcome: after, stored: outcomeText(after).baseline === "keep" ? null : r.after });
}

function build(name: PreviewStateName): KeysPageState {
  const page = M.MOCK_PAGE;
  switch (name) {
    case "loading": return start({ ...page, loaded: false });
    case "no-character-profile": return run(start({ ...page, profile: false }, M.MOCK_PER_MAP), { type: "select", code: "ControlLeft" });
    case "per-map-keys": return run(start({ ...page, differing: M.MOCK_DIFFERING }, M.MOCK_PER_MAP), { type: "select", code: "ControlLeft" });
    case "saved-character": return run(start(), { type: "select", code: "KeyA" });
    case "calibration-changed": return run(start(page, M.MOCK_RECALIBRATED), { type: "select", code: "KeyA" });
    case "keys-unreadable": return start(page, M.MOCK_UNREADABLE);
    case "items-unreadable": return run(start(page, M.MOCK_ITEMS_UNREADABLE), { type: "select", code: "ControlLeft" });
    case "item-no-longer-available": return run(start(page, M.MOCK_GONE), { type: "select", code: "KeyX" });
    case "other-client-item": return run(start(page, M.MOCK_OTHER_CLIENT), { type: "select", code: "KeyS" });
    case "running": return run(start({ ...page, running: true }), { type: "select", code: "Delete" });
    case "unsaved": return run(start(), ...UNSAVED);
    // the existing error state: Ctrl is made the HP potion key and labelled Red Potion, so it is both a role conflict and
    // an attack key whose label is not an attack (D-7 (c): Save refused)
    case "role-conflict": return run(start(), { type: "role", role: "hp_potion", name: "ctrl" },
      { type: "item", target: "draft", code: "ControlLeft", id: "red_potion" }, { type: "select", code: "ControlLeft" });
    // D-7 (c): a skill on the attack key is allowed, with an advisory
    case "advisory-skill-on-attack":
      return run(start(), { type: "item", target: "draft", code: "ControlLeft", id: "lucky_seven" }, { type: "select", code: "ControlLeft" });
    case "capability-off":
      return run(start({ ...page, status: { attack: "off", hp_potion: "off", mp_potion: "not_authorized" } }), { type: "select", code: "ControlLeft" });
    case "no-map": return run(start({ ...page, mapOpen: false }), { type: "select", code: "KeyA" });
    case "saving": return run(start(), ...UNSAVED, { type: "save/start" });
    case "save-verified": return afterSave("verified");
    case "save-unverified": return afterSave("unverified");
    case "save-refused": return afterSave("refused");
    case "save-not-saved": return afterSave("not-saved");
    case "save-checking": return afterSave("unknown", true);
    case "save-no-answer": return afterSave("no-answer-silent");
    case "changed-elsewhere": return afterSave("changed-elsewhere");
    case "save-earlier-landed": return afterSave("earlier-landed");
    case "import-source": return run(start(), { type: "import/open" });
    case "import-game-not-connected":
      return run(start({ ...page, connected: false }), { type: "import/open" }, { type: "import/error", source: "game", error: M.GAME_NOT_CONNECTED });
    case "import-file-refused": return run(start(), { type: "import/open" }, { type: "import/error", source: "file", error: M.FILE_REFUSED });
    case "import-level1":
      return run(start({ ...page, suggestions: false }), { type: "import/open" },
        { type: "import/picture", source: "game", label: M.MOCK_GAME_LABEL, image: null, width: 800, height: 600, cells: null, notice: M.LEVEL1_NOTICE },
        { type: "item", target: "import", code: "KeyS", id: "claw_booster" }, { type: "item", target: "import", code: "End", id: "orange_potion" },
        { type: "import/select", code: "KeyS" });
    case "import-review":
      return run(start(), { type: "import/open" },
        { type: "import/picture", source: "game", label: M.MOCK_GAME_LABEL, image: null, width: 800, height: 600, cells: M.MOCK_SCAN, notice: null });
    case "import-suggestions-unavailable":
      return run(start(), { type: "import/open" },
        { type: "import/picture", source: "file", label: M.mockFileLabel(1600, 1200), image: null, width: 1600, height: 1200, cells: null, notice: M.OTHER_SCALE });
    case "item-picker": return run(start(), { type: "select", code: "KeyA" }, { type: "picker/open", target: "draft", code: "KeyA" });
    case "role-key-dialog": return run(start(), { type: "select", code: "ControlLeft" }, { type: "dialog", dialog: { kind: "roleKey", role: "attack" } });
    case "wizard-keys":
    case "wizard-next-unsaved": return run(start(), ...UNSAVED, { type: "select", code: "KeyA" });
  }
}

const isName = (x: string | null): x is PreviewStateName => !!x && (PREVIEW_STATES as readonly string[]).includes(x);

export function previewFixture(search: string): PreviewFixture {
  const q = new URLSearchParams(search);
  const want = q.get("state");
  const name: PreviewStateName = isName(want) ? want : "saved-character";
  const save = M.MOCK_SAVES.some((m) => m.value === q.get("save")) ? (q.get("save") as M.MockSave) : "verified";
  const file = (["ok", "other-scale", "refused"] as const).find((f) => f === q.get("file")) ?? "ok";
  return { name, state: build(name), view: name.startsWith("wizard-") ? "wizard" : "page", confirmNext: name === "wizard-next-unsaved", save, file };
}
