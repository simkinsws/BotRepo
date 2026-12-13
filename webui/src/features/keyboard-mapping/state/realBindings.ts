/* The page's REAL data (spec revision 3.3, 5.2 / 5.5 / 7.5; C-2): the `keys_catalog` and `keys_state` pushes of
   msbot/ui/keys_commands.py read into the page's own types, and the page backend (KeysBackend) over the bridge. The
   bridge is INJECTED (KeysIo: send + subscribe), so this module never imports it: the screen that hosts the page passes
   bridge/client's functions; the tests pass a fake.

   A request (`keys.catalog` / `keys.state`, args {}) is answered by a PUSH on its channel and then the command's reply
   (Python pushes first; both travel in order on the Qt thread). The payload is the last push on that channel after the
   command was sent and before its accepted reply; a refused reply, no reply within the time, or no push = no answer.

   What the page takes from keys.state, and what it computes itself:
   - the stored set (rev 0 / -1 / n, the three role keys, the items, the layout / catalog stamps, first_from,
     items_unreadable, calibration_changed + calibrated_at), the role statuses, the allowed / fixed / pressable keys, the
     defaults, the HP level bounds, `profile`, `running`, the per-map keys and the maps that differ;
   - rev -1 carries no role keys (null): the draft starts from the backend defaults (7.5 "Reset to defaults or correct
     the keys, then Save"); nothing else is invented;
   - `marks` (no longer available / not on this keyboard) are not read: the page derives the same marks from the
     received catalog and its board (characterKeys.unavailableItems), the same rule as character_keys.marks;
   - the role statuses' `when` texts are not read: the page words them itself (characterKeys.whenUsed);
   - 0.1.6 key scope P1 (display only): rev 0's first_from_text (how the banner names the map the keys come from) and
     the MP potion's status (MP_ROLE_STATUS; missing or unknown reads as "not_enabled": never claimed as used);
     round 4 R3-m5: each `maps` entry's `label` names a differing map (its folder name without one);
   - `running` other than an explicit false counts as running, and `profile` other than an explicit true as none
     (fail closed).

   Import (C-7 contract, `KM_IMPORT_C7_CONTRACT.md`): keys.capture / keys.scan (C-9) / keys.import_drop, args exactly {},
   and the one `keys_import` push channel (below, "Import from the game"). INV-67 (owner, 2026-12-10): keys.import_file,
   the customer From file source, is gone. */
import { type KeyRoles, type KeyRules, type MpRoleStatus, type RoleStatus, type StoredKeys, MP_ROLE_STATUS, keyText } from "./characterKeys";
import { type KeysBackend, type KeysPageData, type PictureResult, type ScanOutcome, IMPORT_UNAVAILABLE } from "./keysPage";
import type { ScanCell } from "./keysImport";
import { SCAN_FAILED } from "./importFlow";
import { SAVE_TIMEOUT_MS, type SaveReply } from "./saveKeys";
import { CATALOG_CHANNEL, CATALOG_CMD, type Decoded, type Received, SAVE_CMD, STATE_CHANNEL, STATE_CMD, decodeReceived } from "./wire";

/** the bridge, as the page needs it (bridge/client.ts send / subscribe) */
export interface KeysIo {
  send(cmd: string, args: Record<string, unknown>, timeoutMs: number): Promise<{ ok: boolean; detail: string }>;
  subscribe(channel: string, cb: (payload: unknown) => void): () => void;
}

/** a pushed payload, or why there is none (the reply's text, or that no data came) */
export type Fetched = { ok: true; payload: unknown } | { ok: false; detail: string };

export const NO_DATA = "no data came with the reply";

/** One request command and the push it answers with (see the header). */
export async function request(io: KeysIo, cmd: string, channel: string, timeoutMs: number): Promise<Fetched> {
  let got: { payload: unknown } | null = null;
  const off = io.subscribe(channel, (payload) => { if (payload !== undefined) got = { payload }; });
  let r: { ok: boolean; detail: string };
  try { r = await io.send(cmd, {}, timeoutMs); } finally { off(); }
  if (!r.ok) return { ok: false, detail: r.detail };
  const g = got as { payload: unknown } | null;
  return g ? { ok: true, payload: g.payload } : { ok: false, detail: NO_DATA };
}

/** what one keys.state push says, in the page's types */
export interface KeysStateView {
  stored: StoredKeys;
  status: RoleStatus;
  /** the role rules without the attack-label rule (that one comes with keys.catalog) */
  rules: Omit<KeyRules, "attackLabel">;
  profile: boolean;
  running: boolean;
  /** rev 0: the maps whose saved keys differ (6.2), with their keys in words */
  differing: { map: string; keys: string }[];
  /** C-9: the bot has scan reference data for this client (keys.state `suggestions`) */
  suggestions: boolean;
}

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
const isStrList = (x: unknown): x is string[] => Array.isArray(x) && x.every((c) => typeof c === "string");
const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
const isInt = (x: unknown): x is number => isNum(x) && Number.isInteger(x);
const str = (x: unknown): string | null => (typeof x === "string" ? x : null);

function roles(x: unknown): KeyRoles | null {
  if (!isObj(x) || typeof x.attack_key !== "string" || typeof x.hp_potion_key !== "string" || !isNum(x.hp_potion_pct)) return null;
  return { attack_key: x.attack_key, hp_potion_key: x.hp_potion_key, hp_potion_pct: x.hp_potion_pct };
}

/** "attack X, HP potion End below 60 %" for one map entry of keys.state's `maps` */
export function mapKeysText(m: Record<string, unknown>): string {
  const atk = typeof m.attack_key === "string" ? `attack ${keyText(m.attack_key)}` : "attack unreadable";
  const hp = typeof m.hp_potion_key !== "string" ? "HP potion unreadable" : !m.hp_potion_key ? "no HP potion"
    : `HP potion ${keyText(m.hp_potion_key)}${isNum(m.hp_potion_pct) ? ` below ${m.hp_potion_pct} %` : ""}`;
  return `${atk}, ${hp}`;
}

const ATTACK_STATUS: readonly string[] = ["on", "off", "not_approved", "no_input"];

/** One `keys_state` push (msbot/ui/keys_commands.py KeysCommands.state). A wrong shape is an error: the page shows
    nothing it cannot read. */
export function decodeState(p: unknown): Decoded<KeysStateView> {
  const bad = (what: string): Decoded<KeysStateView> => ({ ok: false, error: `the saved keys' data: ${what}` });
  if (!isObj(p)) return bad("not an object");
  const rev = p.rev;
  if (!isInt(rev) || rev < -1) return bad("rev is not a revision");
  const defaults = roles(p.defaults);
  if (!defaults) return bad("no defaults");
  // rev -1: the file could not be read; Python sends no role keys, the draft starts from the defaults
  const own = rev === -1 ? defaults : roles(p);
  if (!own) return bad("the role keys are missing");
  const items = p.items ?? {};
  if (!isObj(items) || !Object.values(items).every((v) => typeof v === "string")) return bad("items is not {key: item}");
  const status = isObj(p.roles) ? p.roles : {};
  const st = (role: string): string | null => (isObj(status[role]) ? str((status[role] as Record<string, unknown>).status) : null);
  const attack = st("attack"), hp = st("hp_potion"), mpRaw = st("mp_potion");
  if (!attack || !ATTACK_STATUS.includes(attack) || !hp || !ATTACK_STATUS.includes(hp)) return bad("the role statuses are not on / off / not_approved / no_input");
  const mp: MpRoleStatus = mpRaw && (MP_ROLE_STATUS as readonly string[]).includes(mpRaw) ? mpRaw as MpRoleStatus : "not_enabled";
  const allowed = isObj(p.allowed) ? p.allowed : {};
  const fixed = isObj(p.fixed) ? p.fixed : {};
  if (!isStrList(allowed.attack) || !isStrList(allowed.hp_potion)) return bad("the allowed keys are missing");
  const move = [fixed.left, fixed.right, fixed.up, fixed.down];
  if (!move.every((k) => typeof k === "string") || typeof fixed.jump !== "string") return bad("the fixed keys are missing");
  if (!isStrList(p.pressable)) return bad("the pressable keys are missing");
  if (!isNum(p.min_hp_pct) || !isNum(p.max_hp_pct)) return bad("the HP level bounds are missing");
  const stored: StoredKeys = {
    rev, ...own, items: { ...(items as Record<string, string>) },
    layout: str(p.layout) ?? "", catalog: str(p.catalog) ?? "", first_from: str(p.first_from),
    ...(rev === 0 && str(p.first_from_text) ? { first_from_text: str(p.first_from_text) } : {}),
    calibration_changed: p.calibration_changed === true, calibrated_at: isNum(p.calibrated_at) ? p.calibrated_at : null,
    ...(p.items_unreadable === true ? { items_unreadable: true } : {}),
  };
  const differs = isStrList(p.differs) ? p.differs : [];
  const maps = Array.isArray(p.maps) ? p.maps.filter(isObj) : [];
  // round 4 R3-m5: each map by the label the app sends (the banner's way: "<name> (<id>)"); its folder name without one
  const differing = differs.map((name) => {
    const m = maps.find((x) => x.map === name);
    return { map: (m && str(m.label)) || name, keys: m ? mapKeysText(m) : "other keys" };
  });
  return { ok: true, value: {
    stored,
    status: { attack: attack as RoleStatus["attack"], hp_potion: hp as RoleStatus["hp_potion"], mp_potion: mp },
    rules: { allowedAttack: [...allowed.attack], allowedHp: [...allowed.hp_potion], minHpPct: p.min_hp_pct, maxHpPct: p.max_hp_pct,
      pressable: [...p.pressable], fixedMove: move as string[], fixedJump: fixed.jump, defaults },
    profile: p.profile === true,
    running: p.running !== false,
    differing,
    suggestions: p.suggestions === true,
  } };
}

/** the page data from the two pushes and what the host knows (game connection, client, character calibration, and the
    live run state; without it, keys.state's `running` as read) */
export function pageDataOf(v: KeysStateView, r: Received, host: { connected: boolean; client: KeysPageData["client"]; calibrated: boolean; running?: boolean }): KeysPageData {
  return { loaded: true, mapOpen: true, running: host.running ?? v.running, connected: host.connected, client: host.client,
    status: v.status, rules: { ...v.rules, attackLabel: r.attackLabel }, calibrated: host.calibrated, profile: v.profile,
    differing: v.differing,
    // C-9: the bot scans the held picture only where it has this client's reference data
    suggestions: v.suggestions };
}

/** keys.catalog then keys.state: everything the page needs to open, or why it cannot */
export async function loadKeys(io: KeysIo, timeoutMs = SAVE_TIMEOUT_MS): Promise<{ ok: true; received: Received; view: KeysStateView } | { ok: false; detail: string }> {
  const c = await request(io, CATALOG_CMD, CATALOG_CHANNEL, timeoutMs);
  if (!c.ok) return c;
  const received = decodeReceived(c.payload);
  if (!received.ok) return { ok: false, detail: received.error };
  const s = await request(io, STATE_CMD, STATE_CHANNEL, timeoutMs);
  if (!s.ok) return s;
  const view = decodeState(s.payload);
  if (!view.ok) return { ok: false, detail: view.error };
  return { ok: true, received: received.value, view: view.value };
}

/** The words when the page cannot open, from the refusal's detail. The bridge refuses every keys.* command with "open a
    map first" while no map is open (command_bridge.py _phase); for keys that reads as if they were the map's, so it is
    said in the keys' own words (review NIT). */
export const KEYS_NEED_MAP = "The bot reads your keys only while a map is open (they are your character's keys, used on every map). Choose your map first, then come back here.";
export const loadFailureText = (detail: string): string =>
  (detail === "open a map first" ? KEYS_NEED_MAP : `Your keys could not be read: ${detail}.`);

/** the text of a backend without Import (keysPage.IMPORT_UNAVAILABLE) */
export { IMPORT_UNAVAILABLE };

// ------------------------------------------------------------------------------------------------ Import from the game
export const CAPTURE_CMD = "keys.capture";
export const SCAN_CMD = "keys.scan";
export const IMPORT_DROP_CMD = "keys.import_drop";
/** the one push channel of Import: every message has `kind` and `seq` (an increasing integer) */
export const IMPORT_CHANNEL = "keys_import";
/** the time limit of the commands' REPLIES (keys.capture replies once its display copy is made and pushed) */
export const IMPORT_REPLY_MS = 10_000;
/** keys.capture: after its ok:true, the picture push must come within this time (contract) */
export const PICTURE_WAIT_MS = 5_000;
/** keys.scan: after its ok:true, its result must come within this time (the bot gives up after 20 + 2 s) */
export const SCAN_WAIT_MS = 30_000;
/** the page's own texts (the bot's refusal reasons are shown as sent) */
export const PICTURE_LATE = "the bot did not send the picture";
export const PICTURE_UNUSABLE = "the picture the bot sent could not be shown";

/** one `keys_import` message; a picture comes already checked (`picture.ok` false: it cannot be shown) */
export type ImportMessage =
  | { kind: "picture"; seq: number; source: string; picture: PictureResult }
  | { kind: "scan"; seq: number; picture: number; scan: ScanOutcome }
  | { kind: "cleared"; seq: number; reason: string };

const SCAN_STATUS: readonly string[] = ["done", "not_found", "cut_off", "failed", "cancelled"];

/** the cells of a scan push, or null when ANY cell is malformed (then nothing of it is shown: never a guess) */
function scanCells(x: unknown): ScanCell[] | null {
  if (!Array.isArray(x) || x.length === 0) return null;
  const out: ScanCell[] = [];
  for (const c of x) {
    if (!isObj(c) || typeof c.code !== "string" || c.code === "") return null;
    if (c.status === "found" && typeof c.item === "string" && c.item !== "") out.push({ code: c.code, status: "found", item: c.item });
    else if (c.status === "check" && isStrList(c.candidates)) out.push({ code: c.code, status: "check", candidates: [...c.candidates] });
    else if (c.status === "empty") out.push({ code: c.code, status: "empty" });
    else return null;
  }
  return out;
}

/** the display copy the page puts in an <img>: a PNG or JPEG data URL only (never a URL the view would fetch) */
const IMAGE_URL = /^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/]+={0,2}$/;
const isSize = (x: unknown): x is number => isInt(x) && x > 0;

/** One `keys_import` push (msbot/ui/keys_commands.py). Null: not a message of this channel (no `seq`, an unknown kind,
    no `source`), so nothing can be matched with it. */
export function decodeImport(p: unknown): ImportMessage | null {
  if (!isObj(p) || !isInt(p.seq)) return null;
  const seq = p.seq;
  switch (p.kind) {
    case "picture": {
      if (typeof p.source !== "string") return null;
      const { label, image, width, height, notice } = p;
      const ok = typeof label === "string" && label !== "" && typeof image === "string" && IMAGE_URL.test(image) && isSize(width) && isSize(height);
      return { kind: "picture", seq, source: p.source, picture: ok
        ? { ok: true, label, image, width, height, suggestions: p.suggestions === true,
          notice: typeof notice === "string" && notice !== "" ? notice : null }
        : { ok: false, error: PICTURE_UNUSABLE } };
    }
    case "scan": {
      if (!isInt(p.picture) || typeof p.status !== "string" || !SCAN_STATUS.includes(p.status)) return null;
      const cells = p.status === "done" ? scanCells(p.cells) : null;
      const notice = typeof p.notice === "string" && p.notice !== "" ? p.notice : SCAN_FAILED;
      return { kind: "scan", seq, picture: p.picture, scan: cells ? { ok: true, cells } : { ok: false, notice } };
    }
    case "cleared": return { kind: "cleared", seq, reason: typeof p.reason === "string" ? p.reason : "" };
    default: return null;
  }
}

/** The page backend over the bridge. `onState`: every stored set re-read (after a Save, "Load the saved keys") also
    refreshes the page data.

    Import: a request subscribes to `keys_import` BEFORE its command is sent and takes only messages with a `seq` above
    the highest this backend had seen (correlation by kind, source and seq):
    - capture(): keys.capture {}; Python pushes the picture (source "game") and then replies, so the picture may come
      first. A refusal is the error; after ok:true the picture must have come, or come within PICTURE_WAIT_MS.
    - scan(): keys.scan {} (C-9) for the picture this backend gave the page; the first `scan` naming that picture's seq.
      A refusal, a late answer (SCAN_WAIT_MS after ok:true) or a malformed one: Level 1 with a notice, never a guess.
    - drop(): keys.import_drop {}; its reply is not needed (always ok, idempotent).
    - cleared(cb): a `cleared` above the seq of the picture this backend gave the page, and not after its own drop. */
export function realBackend(io: KeysIo, onState?: (v: KeysStateView) => void): KeysBackend {
  /** the highest `keys_import` seq seen */
  let seen = Number.NEGATIVE_INFINITY;
  /** the seq of the picture given to the page, until cleared or dropped */
  let held: number | null = null;
  const note = (m: ImportMessage) => { if (m.seq > seen) seen = m.seq; };

  function ask<R extends { ok: boolean }>(cmd: string, pick: (m: ImportMessage) => R | null, waitMs: number,
    refused: (text: string) => R, late: R, hold: boolean): Promise<R> {
    return new Promise((resolve) => {
      const floor = seen;
      let got: { seq: number; r: R } | null = null;
      let replied = false, done = false;
      let timer: ReturnType<typeof setTimeout> | undefined;
      let off: () => void = () => undefined;
      const finish = (r: R, seq: number | null) => {
        if (done) return;
        done = true;
        off();
        if (timer !== undefined) clearTimeout(timer);
        if (hold && r.ok && seq !== null) held = seq;
        resolve(r);
      };
      off = io.subscribe(IMPORT_CHANNEL, (p) => {
        const m = decodeImport(p);
        if (!m || m.seq <= floor) return;
        note(m);
        if (got) return;
        const r = pick(m);
        if (!r) return;
        got = { seq: m.seq, r };
        if (replied) finish(r, m.seq);
      });
      void io.send(cmd, {}, IMPORT_REPLY_MS).then((reply) => {
        if (!reply.ok) { finish(refused(reply.detail || "refused by the app"), null); return; }
        replied = true;
        if (got) finish(got.r, got.seq);
        else timer = setTimeout(() => finish(late, null), waitMs);
      });
    });
  }

  return {
    importAvailable: true,
    async save(args, timeoutMs): Promise<SaveReply> {
      const r = await io.send(SAVE_CMD, args as unknown as Record<string, unknown>, timeoutMs);
      return { ok: r.ok, detail: r.detail };
    },
    async state(timeoutMs) {
      const f = await request(io, STATE_CMD, STATE_CHANNEL, timeoutMs);
      if (!f.ok) return null;
      const v = decodeState(f.payload);
      if (!v.ok) { console.warn("keys.state not understood:", v.error); return null; }
      onState?.(v.value);
      return v.value.stored;
    },
    capture: () => ask<PictureResult>(CAPTURE_CMD, (m) => (m.kind === "picture" && m.source === "game" ? m.picture : null),
      PICTURE_WAIT_MS, (error) => ({ ok: false, error }), { ok: false, error: PICTURE_LATE }, true),
    scan: () => {
      const mine = held;
      return ask<ScanOutcome>(SCAN_CMD, (m) => (m.kind === "scan" && m.picture === mine ? m.scan : null), SCAN_WAIT_MS,
        () => ({ ok: false, notice: SCAN_FAILED }), { ok: false, notice: SCAN_FAILED }, false);
    },
    drop() {
      held = null;
      void io.send(IMPORT_DROP_CMD, {}, IMPORT_REPLY_MS);
    },
    cleared(cb) {
      return io.subscribe(IMPORT_CHANNEL, (p) => {
        const m = decodeImport(p);
        if (!m) return;
        note(m);
        if (m.kind === "cleared" && held !== null && m.seq > held) { held = null; cb(m.reason); }
      });
    },
  };
}
