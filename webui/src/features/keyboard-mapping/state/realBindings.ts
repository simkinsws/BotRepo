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
   - `running` other than an explicit false counts as running, and `profile` other than an explicit true as none
     (fail closed). */
import { type KeyRoles, type KeyRules, type RoleStatus, type StoredKeys, keyText } from "./characterKeys";
import { type KeysBackend, type KeysPageData, IMPORT_UNAVAILABLE } from "./keysPage";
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

const ATTACK_STATUS: readonly string[] = ["on", "off", "not_approved"];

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
  const attack = st("attack"), hp = st("hp_potion");
  if (!attack || !ATTACK_STATUS.includes(attack) || !hp || !ATTACK_STATUS.includes(hp)) return bad("the role statuses are not on / off / not_approved");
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
    calibration_changed: p.calibration_changed === true, calibrated_at: isNum(p.calibrated_at) ? p.calibrated_at : null,
    ...(p.items_unreadable === true ? { items_unreadable: true } : {}),
  };
  const differs = isStrList(p.differs) ? p.differs : [];
  const maps = Array.isArray(p.maps) ? p.maps.filter(isObj) : [];
  const differing = differs.map((name) => {
    const m = maps.find((x) => x.map === name);
    return { map: name, keys: m ? mapKeysText(m) : "other keys" };
  });
  return { ok: true, value: {
    stored,
    status: { attack: attack as RoleStatus["attack"], hp_potion: hp as RoleStatus["hp_potion"], mp_potion: "not_authorized" },
    rules: { allowedAttack: [...allowed.attack], allowedHp: [...allowed.hp_potion], minHpPct: p.min_hp_pct, maxHpPct: p.max_hp_pct,
      pressable: [...p.pressable], fixedMove: move as string[], fixedJump: fixed.jump, defaults },
    profile: p.profile === true,
    running: p.running !== false,
    differing,
  } };
}

/** the page data from the two pushes and what the host knows (game connection, client, character calibration, and the
    live run state; without it, keys.state's `running` as read) */
export function pageDataOf(v: KeysStateView, r: Received, host: { connected: boolean; client: KeysPageData["client"]; calibrated: boolean; running?: boolean }): KeysPageData {
  return { loaded: true, mapOpen: true, running: host.running ?? v.running, connected: host.connected, client: host.client,
    status: v.status, rules: { ...v.rules, attackLabel: r.attackLabel }, calibrated: host.calibrated, profile: v.profile,
    differing: v.differing,
    // Import's suggestions (Level 2, 9.3) are not part of this version (C-7 / C-9)
    suggestions: false };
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

/** Import from the game is not part of this version (D-3 / D-4, C-7 / C-9): the backend says so (importAvailable false:
    the button is disabled, the dialog cannot open) and both sources refuse as well; nothing is captured */
export { IMPORT_UNAVAILABLE };

/** The page backend over the bridge. `onState`: every stored set re-read (after a Save, "Load the saved keys") also
    refreshes the page data. */
export function realBackend(io: KeysIo, onState?: (v: KeysStateView) => void): KeysBackend {
  return {
    importAvailable: false,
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
    capture: async () => ({ ok: false, error: IMPORT_UNAVAILABLE }),
    importFile: async () => ({ ok: false, error: IMPORT_UNAVAILABLE }),
    drop: () => {},
  };
}
