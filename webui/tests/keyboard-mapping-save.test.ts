/* Keyboard Mapping C-2 (spec revision 3.3, 5.2 / 5.4 / 5.5 / 7.5): the real-data adapter (the keys_catalog / keys_state
   pushes as msbot/ui/keys_commands.py sends them, bbe348e), the role rules it yields, and ONE complete Save through the
   real page backend (realBindings.realBackend) over a FAKE bridge: every outcome of 5.4 (`verified` as the normal
   reply, refused / not_saved / unverified as `ok: false` + JSON), `stored_rev`, `failed: ...`, timeouts, the pinned
   pre-handler list and next_rev. No bridge, no Python process, no key. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";

const B = await import("../src/features/keyboard-mapping/state/backendKeys.ts");
const C = await import("../src/features/keyboard-mapping/state/itemCatalog.ts");
const MC = await import("../src/features/keyboard-mapping/preview/mockCatalog.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const W = await import("../src/features/keyboard-mapping/state/wire.ts");
const S = await import("../src/features/keyboard-mapping/state/saveKeys.ts");
const RB = await import("../src/features/keyboard-mapping/state/realBindings.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");

type Reply = { ok: boolean; detail: string };
type Step = { push?: [string, unknown]; reply: Reply };

/** a fake bridge: each send is answered by `script` (an optional push on a channel, then the reply, in that order as
    Python does it); every send is recorded with its time limit */
function fakeIo(script: (cmd: string, args: Record<string, unknown>) => Step) {
  const subs = new Map<string, Set<(p: unknown) => void>>();
  const sent: { cmd: string; args: Record<string, unknown>; timeoutMs: number }[] = [];
  const io = {
    subscribe(channel: string, cb: (p: unknown) => void) {
      if (!subs.has(channel)) subs.set(channel, new Set());
      subs.get(channel)!.add(cb);
      return () => { subs.get(channel)?.delete(cb); };
    },
    async send(cmd: string, args: Record<string, unknown>, timeoutMs: number): Promise<Reply> {
      sent.push({ cmd, args, timeoutMs });
      const s = script(cmd, args);
      if (s.push) for (const cb of [...(subs.get(s.push[0]) ?? [])]) cb(s.push[1]);
      return s.reply;
    },
  };
  return { io, sent, listeners: (ch: string) => subs.get(ch)?.size ?? 0 };
}

/** a keys_state push as KeysCommands.state builds it (through JSON text) */
const statePush = (o: Record<string, unknown> = {}) => JSON.parse(JSON.stringify({
  rev: 7, attack_key: "ctrl", hp_potion_key: "delete", hp_potion_pct: 50.0, items: { ...M.MOCK_SAVED.items }, marks: {},
  items_unreadable: false, layout: "ansi104.1", catalog: "items.3", first_from: "map settings 100040000", calibration_changed: false,
  calibrated_at: 1765300000.25, seq: 4, profile: true, error: null,
  roles: { attack: { status: "on", when: "pressed in bursts while Combat is On" }, hp_potion: { status: "on", when: "x" },
    mp_potion: { status: "not_enabled", when: "not enabled in this build" } },
  allowed: { attack: [...M.MOCK_RULES.allowedAttack], hp_potion: [...M.MOCK_RULES.allowedHp] },
  fixed: { left: "left", right: "right", up: "up", down: "down", jump: "alt" }, reserved: ["F12"], pressable: [...B.PRESSABLE_NAMES],
  codes: { ...B.BACKEND_TO_CODE }, defaults: { attack_key: "ctrl", hp_potion_key: "", hp_potion_pct: 50.0 }, min_hp_pct: 30.0, max_hp_pct: 95.0,
  running: false, maps: [{ map: "100040000", kind: "map", attack_key: "ctrl", hp_potion_key: "delete", hp_potion_pct: 50.0 }], differs: [],
  ...o,
}));

const catalogPush = () => JSON.parse(JSON.stringify({
  layout: { version: "ansi104.1", codes: [...M.MOCK_LAYOUT.codes] },
  catalog: { version: "items.3", items: MC.MOCK_CATALOG.items.map((x) => ({ ...x, retired: !!x.retired })) },
  codes: { ...B.BACKEND_TO_CODE }, reserved: ["F12"], attack_label: { functions: ["attack"], kinds: ["skill"], skill_advisory: "..." },
  provisional: true,
}));

const R = M.MOCK_RECEIVED;
const saved = M.MOCK_SAVED;

// ------------------------------------------------------------------------------------------------ the adapter
test("keys.state: a stored set (rev 7) is read into the page's types; the role rules come from the push", () => {
  const v = RB.decodeState(statePush());
  assert.ok(v.ok, v.ok ? "" : v.error);
  if (!v.ok) return;
  assert.ok(K.sameKeys(v.value.stored, saved));
  assert.deepEqual([v.value.stored.rev, v.value.stored.layout, v.value.stored.catalog, v.value.stored.first_from, v.value.stored.calibration_changed],
    [7, "ansi104.1", "items.3", "map settings 100040000", false]);
  assert.equal(v.value.stored.items_unreadable, undefined);
  assert.deepEqual(v.value.status, { attack: "on", hp_potion: "on", mp_potion: "not_enabled" });
  assert.equal(v.value.stored.first_from_text, undefined);                          // only rev 0 carries it
  assert.deepEqual(v.value.rules, { allowedAttack: M.MOCK_RULES.allowedAttack, allowedHp: M.MOCK_RULES.allowedHp, minHpPct: 30, maxHpPct: 95,
    pressable: B.PRESSABLE_NAMES, fixedMove: ["left", "right", "up", "down"], fixedJump: "alt", defaults: M.MOCK_RULES.defaults });
  assert.deepEqual([v.value.profile, v.value.running, v.value.differing], [true, false, []]);
  // the page data: the attack-label rule from keys.catalog; Import's suggestions are not part of this version
  const page = RB.pageDataOf(v.value, R, { connected: true, client: "cosmic", calibrated: true });
  assert.deepEqual(page.rules.attackLabel, { functions: ["attack"], kinds: ["skill"] });
  assert.deepEqual([page.loaded, page.mapOpen, page.suggestions, page.running], [true, true, false, false]);
  // the live run state from the app wins over keys.state's `running` as read (either way)
  assert.equal(RB.pageDataOf(v.value, R, { connected: true, client: "cosmic", calibrated: true, running: true }).running, true);
  const wasRunning = { ...v.value, running: true };
  assert.equal(RB.pageDataOf(wasRunning, R, { connected: true, client: "cosmic", calibrated: true }).running, true);
  assert.equal(RB.pageDataOf(wasRunning, R, { connected: true, client: "cosmic", calibrated: true, running: false }).running, false);
});

test("keys.state: rev 0 (per-map keys and the maps that differ), rev -1 (no role keys: the defaults), items unreadable", () => {
  const r0 = RB.decodeState(statePush({ rev: 0, items: {}, layout: null, catalog: null, first_from: "map settings 100040000",
    maps: [{ map: "100040000", kind: "map", attack_key: "ctrl", hp_potion_key: "delete", hp_potion_pct: 50.0 },
      { map: "104040001", kind: "map", attack_key: "x", hp_potion_key: "", hp_potion_pct: 50.0 },
      { map: "farm_b", kind: "setup", attack_key: "ctrl", hp_potion_key: "end", hp_potion_pct: 60.0 }],
    differs: ["104040001", "farm_b"] }));
  assert.ok(r0.ok);
  if (!r0.ok) return;
  assert.deepEqual([r0.value.stored.rev, r0.value.stored.first_from, r0.value.stored.layout], [0, "map settings 100040000", ""]);
  assert.equal(r0.value.stored.first_from_text, undefined);                         // not sent: the banner shows first_from
  // 0.1.6 key scope P1: the banner's name for the map, as keys.state sends it (display only; first_from unchanged)
  const named = RB.decodeState(statePush({ rev: 0, items: {}, first_from: "map settings 100040000",
    first_from_text: "the settings of The Forest South of Ellinia (100040000)" }));
  assert.ok(named.ok && named.value.stored.first_from_text === "the settings of The Forest South of Ellinia (100040000)"
    && named.value.stored.first_from === "map settings 100040000");
  const late = RB.decodeState(statePush({ first_from_text: "the settings of X (1)" }));    // rev 7: never a banner text
  assert.ok(late.ok && late.value.stored.first_from_text === undefined);
  assert.deepEqual(r0.value.differing, [{ map: "104040001", keys: "attack X, no HP potion" }, { map: "farm_b", keys: "attack L Ctrl, HP potion End below 60 %" }]);
  // round 4 R3-m5: a map's label from keys.state names it (the banner's way); none, or not a text: its folder name
  const labelled = RB.decodeState(statePush({ rev: 0, items: {}, first_from: "map settings 100040000",
    maps: [{ map: "104040001", kind: "map", label: "Ant Tunnel I (104040001)", attack_key: "x", hp_potion_key: "", hp_potion_pct: 50.0 },
      { map: "farm_b", kind: "setup", label: 7, attack_key: "ctrl", hp_potion_key: "end", hp_potion_pct: 60.0 }],
    differs: ["104040001", "farm_b"] }));
  assert.ok(labelled.ok);
  if (labelled.ok) assert.deepEqual(labelled.value.differing.map((m) => m.map), ["Ant Tunnel I (104040001)", "farm_b"]);
  // rev -1: Python sends null role keys; the draft starts from the backend defaults (7.5), nothing else is invented
  const bad = RB.decodeState(statePush({ rev: -1, attack_key: null, hp_potion_key: null, hp_potion_pct: null, items: {}, layout: null,
    catalog: null, first_from: null, differs: [], error: "Your saved keys could not be read; ..." }));
  assert.ok(bad.ok);
  if (bad.ok) assert.deepEqual([bad.value.stored.rev, bad.value.stored.attack_key, bad.value.stored.hp_potion_key, bad.value.stored.hp_potion_pct,
    bad.value.stored.items], [-1, "ctrl", "", 50, {}]);
  const iu = RB.decodeState(statePush({ items: {}, items_unreadable: true }));
  assert.ok(iu.ok && iu.value.stored.items_unreadable === true && iu.value.stored.rev === 7);
});

test("keys.state: D-6 (a) calibration_changed with its time; statuses incl. not approved; fail closed on running / profile; refusals", () => {
  // Python sends calibration_changed as true / false and the current calibration's time as calibrated_at (seconds)
  const changed = RB.decodeState(statePush({ calibration_changed: true }));
  assert.ok(changed.ok && changed.value.stored.calibration_changed === true && changed.value.stored.calibrated_at === 1765300000.25);
  const noTime = RB.decodeState(statePush({ calibration_changed: true, calibrated_at: null }));
  assert.ok(noTime.ok && noTime.value.stored.calibration_changed === true && noTime.value.stored.calibrated_at === null);
  const same = RB.decodeState(statePush());
  assert.ok(same.ok && same.value.stored.calibration_changed === false);
  // the banner's time: local "YYYY-MM-DD HH:MM" as msbot/readiness.keys_advisory writes it; none when unknown
  assert.equal(K.calibrationTime(new Date(2026, 11, 9, 21, 40).getTime() / 1000), "2026-12-09 21:40");
  assert.equal(K.calibrationTime(new Date(2026, 0, 2, 3, 4, 59).getTime() / 1000), "2026-01-02 03:04");
  for (const t of [null, undefined, Number.NaN, Infinity, 1e20]) assert.equal(K.calibrationTime(t as number | null), null, String(t));
  // HP potions not approved in this version (a status Python sends; the page words it)
  const na = RB.decodeState(statePush({ roles: { attack: { status: "not_approved" }, hp_potion: { status: "not_approved" } } }));
  assert.ok(na.ok);
  if (na.ok) {
    assert.deepEqual(na.value.status, { attack: "not_approved", hp_potion: "not_approved", mp_potion: "not_enabled" });
    assert.deepEqual(K.whenUsed("hp_potion", na.value.status), { used: false, text: "Not used now: HP potions are not approved" });
  }
  // review INV-55 m-2: switched on and approved, but this version sends no game input: never "pressed"
  const ni = RB.decodeState(statePush({ roles: { attack: { status: "no_input" }, hp_potion: { status: "no_input" } } }));
  assert.ok(ni.ok);
  if (ni.ok) {
    assert.deepEqual(ni.value.status, { attack: "no_input", hp_potion: "no_input", mp_potion: "not_enabled" });
    for (const role of ["attack", "hp_potion"] as const)
      assert.deepEqual(K.whenUsed(role, ni.value.status), { used: false, text: "Not used now: not available in this version" });
  }
  // 0.1.6 key scope P1: the MP potion's status as Python sends it; missing or unknown reads as not enabled (never used)
  const mpOn = RB.decodeState(statePush({ roles: { attack: { status: "on" }, hp_potion: { status: "on" }, mp_potion: { status: "on" } } }));
  assert.ok(mpOn.ok && mpOn.value.status.mp_potion === "on");
  for (const st of ["no_hp_key", "no_mp_key"]) {                                    // round 4 MINOR-2: the run's conditions
    const m = RB.decodeState(statePush({ roles: { attack: { status: "on" }, hp_potion: { status: "on" }, mp_potion: { status: st } } }));
    assert.ok(m.ok && m.value.status.mp_potion === st, st);
  }
  for (const roles of [{ attack: { status: "on" }, hp_potion: { status: "on" } },
    { attack: { status: "on" }, hp_potion: { status: "on" }, mp_potion: { status: "pressed" } },
    { attack: { status: "on" }, hp_potion: { status: "on" }, mp_potion: { status: "not_authorized" } }]) {
    const m = RB.decodeState(statePush({ roles }));
    assert.ok(m.ok && m.value.status.mp_potion === "not_enabled", JSON.stringify(roles));
  }
  assert.equal(RB.decodeState(statePush({ roles: { attack: { status: "pressed" }, hp_potion: { status: "on" } } })).ok, false);
  const { running: _r, profile: _p, ...rest } = statePush(); void _r; void _p;
  const fc = RB.decodeState(rest);
  assert.ok(fc.ok && fc.value.running === true && fc.value.profile === false);
  for (const o of [{ rev: "7" }, { rev: -2 }, { defaults: null }, { attack_key: null }, { hp_potion_pct: "50" }, { items: [] },
    { roles: { attack: { status: "maybe" }, hp_potion: { status: "on" } } }, { allowed: {} }, { fixed: { left: "left" } }, { pressable: null },
    { min_hp_pct: null }]) {
    assert.equal(RB.decodeState(statePush(o)).ok, false, JSON.stringify(o));
  }
  assert.equal(RB.decodeState(null).ok, false);
});

test("the attack key's label: ONE rule, the one Python pushes (no list of the page's own)", () => {
  const d = K.withItem(K.draftOf(saved), "ControlLeft", "lucky_seven");
  const codes = (r: typeof M.MOCK_RULES) => { const c = K.checkDraft(d, r, MC.MOCK_CATALOG); return [c.errors.map((p) => p.code), c.advisories.map((p) => p.code)]; };
  assert.deepEqual(codes(M.MOCK_RULES), [[], ["attack-on-skill"]]);
  // the same draft under another pushed rule: the page follows it
  assert.deepEqual(codes({ ...M.MOCK_RULES, attackLabel: { functions: ["attack"], kinds: [] } }), [["attack-label"], []]);
  const atk = K.withItem(K.draftOf(saved), "ControlLeft", "attack");
  assert.deepEqual(K.checkDraft(atk, { ...M.MOCK_RULES, attackLabel: { functions: [], kinds: ["skill"] } }, MC.MOCK_CATALOG).errors.map((p) => p.code), ["attack-label"]);
  assert.deepEqual(K.checkDraft(atk, M.MOCK_RULES, MC.MOCK_CATALOG).errors, []);
});

test("loading: keys.catalog then keys.state, each answered by its push; a refusal or a missing push is no data", async () => {
  const ok = fakeIo((cmd) => cmd === W.CATALOG_CMD ? { push: [W.CATALOG_CHANNEL, catalogPush()], reply: { ok: true, detail: "catalog sent (ansi104.1, items.3)" } }
    : { push: [W.STATE_CHANNEL, statePush()], reply: { ok: true, detail: "state sent" } });
  const l = await RB.loadKeys(ok.io);
  assert.ok(l.ok);
  if (l.ok) { assert.deepEqual(W.receivedProblems(l.received), []); assert.equal(l.view.stored.rev, 7); }
  assert.deepEqual(ok.sent.map((s) => [s.cmd, s.args, s.timeoutMs]), [[W.CATALOG_CMD, {}, 10000], [W.STATE_CMD, {}, 10000]]);
  assert.equal(ok.listeners(W.STATE_CHANNEL) + ok.listeners(W.CATALOG_CHANNEL), 0);              // nothing left subscribed
  const noMap = fakeIo(() => ({ reply: { ok: false, detail: "open a map first" } }));
  assert.deepEqual(await RB.loadKeys(noMap.io), { ok: false, detail: "open a map first" });
  const silent = fakeIo((cmd) => cmd === W.CATALOG_CMD ? { push: [W.CATALOG_CHANNEL, catalogPush()], reply: { ok: true, detail: "x" } }
    : { reply: { ok: true, detail: "state sent" } });
  assert.deepEqual(await RB.loadKeys(silent.io), { ok: false, detail: RB.NO_DATA });
  // a push that arrives with a refused reply is not taken
  const refused = fakeIo(() => ({ push: [W.STATE_CHANNEL, statePush()], reply: { ok: false, detail: "a question is open - answer it first" } }));
  assert.deepEqual(await RB.request(refused.io, W.STATE_CMD, W.STATE_CHANNEL, 10000), { ok: false, detail: "a question is open - answer it first" });
  // Import from the game (C-7): the real backend offers it; its exchange is tested in keyboard-mapping-import.test.ts
  assert.equal(RB.realBackend(ok.io).importAvailable, true);
});

test("loading refused: the bridge's 'open a map first' is said in the keys' own words; other refusals as they are (NIT)", () => {
  assert.equal(RB.loadFailureText("open a map first"), RB.KEYS_NEED_MAP);
  assert.match(RB.KEYS_NEED_MAP, /reads your keys only while a map is open .*your character's keys, used on every map.*Choose your map first/);
  assert.equal(RB.loadFailureText("no reply from the app"), "Your keys could not be read: no reply from the app.");
  assert.equal(RB.loadFailureText(RB.NO_DATA), `Your keys could not be read: ${RB.NO_DATA}.`);
});

// ------------------------------------------------------------------------------------------------ one complete Save
const draft = M.unsavedDraft();                       // White Potion on 1, X cleared, HP level 40
const argsOf = (d = draft, base = saved.rev) => { const a = W.buildSaveArgs(d, base, R); if (!a.ok) throw new Error(a.error); return a.value; };
const ctxOf = (d = draft, base = saved) => ({ draft: d, baseRev: base.rev, received: R, baseline: base });
/** the verified detail as character_keys._decide builds it and json.dumps writes it (Python spacing, 40.0, false) */
const verifiedText = (args: ReturnType<typeof argsOf>, rev: number, patch = "") =>
  `{"outcome": "verified", "rev": ${rev}, "layout": "ansi104.1", "catalog": "items.3", "attack_key": "${args.attack_key}", "hp_potion_key": `
  + `"${args.hp_potion_key}", "hp_potion_pct": ${args.hp_potion_pct.toFixed(1)}, "items": [${args.items.join(", ")}], "calibration_changed": false${patch}}`;
const rejected = (o: Record<string, unknown>): Reply => ({ ok: false, detail: JSON.stringify(o) });
const asState = (d: ReturnType<typeof K.draftOf>, rev: number) => statePush({ rev, attack_key: d.attack_key, hp_potion_key: d.hp_potion_key,
  hp_potion_pct: d.hp_potion_pct, items: { ...d.items } });

/** one Save through the real backend over a fake bridge: the save reply, then (if asked) the keys.state answer */
async function save(reply: Reply, state: Step | null = null, d = draft, base = saved) {
  const f = fakeIo((cmd) => cmd === W.SAVE_CMD ? { reply } : state ?? { reply: { ok: false, detail: "no reply from the app" } });
  let checking = 0;
  const r = await S.runSave(argsOf(d, base.rev), ctxOf(d, base), RB.realBackend(f.io), () => { checking++; });
  return { ...r, sent: f.sent, checking };
}
const stateStep = (p: unknown): Step => ({ push: [W.STATE_CHANNEL, p], reply: { ok: true, detail: "state sent" } });

test("Save: verified (the normal reply) is compared value by value; one different value is NOT confirmed", async () => {
  const a = argsOf();
  const v = await save({ ok: true, detail: verifiedText(a, 8) });
  assert.deepEqual(v.outcome, { kind: "verified", rev: 8 });
  assert.ok(v.stored && K.sameKeys(v.stored, draft) && v.stored.rev === 8 && v.stored.calibration_changed === false);
  assert.equal(v.stored!.calibrated_at, saved.calibrated_at);                       // a save does not change the calibration time
  assert.equal(v.checking, 0);
  // exactly one command, keys.save with the 5.3 fields and the 10 s limit (5.5); no keys.state
  assert.deepEqual(v.sent.map((s) => [s.cmd, s.timeoutMs]), [[W.SAVE_CMD, 10000]]);
  assert.deepEqual(Object.keys(v.sent[0].args), [...W.SAVE_ARG_KEYS]);
  assert.equal((v.sent[0].args.items as number[]).length, 103);
  // a read-back with one other value (rev, the level, one item): unverified, and the stored set is shown
  for (const detail of [verifiedText(a, 9), verifiedText({ ...a, hp_potion_pct: 45 }, 8), verifiedText({ ...a, items: a.items.map((n, i) => (i === 3 ? 7 : n)) }, 8)]) {
    const u = await save({ ok: true, detail }, stateStep(asState(K.draftOf(saved), 8)));
    assert.equal(u.outcome.kind, "unverified", detail);
    assert.deepEqual(u.sent.map((s) => [s.cmd, s.timeoutMs]), [[W.SAVE_CMD, 10000], [W.STATE_CMD, 10000]]);
    assert.ok(u.stored && u.stored.rev === 8);
  }
  // a verified JSON that arrives as ok: false is not a confirmation: unknown, checked
  assert.equal((await save({ ok: false, detail: verifiedText(a, 8) }, stateStep(asState(draft, 8)))).checking, 1);
});

test("Save: refused / not_saved / unverified arrive as ok: false + JSON (Rejected), with the reason; nothing written only for the first two", async () => {
  const r = await save(rejected({ outcome: "refused", code: "keys", reason: "the HP potion key must differ from the attack key" }));
  assert.deepEqual(r.outcome, { kind: "refused", reason: "the HP potion key must differ from the attack key" });
  assert.equal(S.outcomeText(r.outcome).text, "Not saved: the HP potion key must differ from the attack key. Nothing was written.");
  assert.equal(r.sent.length, 1);
  const n = await save(rejected({ outcome: "not_saved", reason: "the keys file could not be written (PermissionError)" }));
  assert.deepEqual(n.outcome, { kind: "not_saved", reason: "the keys file could not be written (PermissionError)" });
  assert.equal(n.sent.length, 1);
  const u = await save(rejected({ outcome: "unverified", reason: "the saved values differ from the intended ones: items" }),
    stateStep(asState(K.withItem(draft, "KeyQ", "haste"), 8)));
  assert.equal(u.outcome.kind, "unverified");
  assert.doesNotMatch(S.outcomeText(u.outcome).text, /nothing (was )?written/i);
  assert.ok(u.stored && u.stored.items.KeyQ === "haste");                         // the stored set, as read back
  assert.deepEqual(u.sent.map((s) => s.cmd), [W.SAVE_CMD, W.STATE_CMD]);
  assert.equal(S.outcomeText(u.outcome).baseline, "stored");
  assert.match(S.outcomeText(u.outcome).text, /Showing what is saved now/);
});

test("Save: unverified AND the follow-up keys.state unanswered: its own words (reopen the page), the baseline is kept (MINOR-3)", async () => {
  const reason = "the saved values differ from the intended ones: items";
  for (const reply of [rejected({ outcome: "unverified", reason }), { ok: true, detail: verifiedText({ ...argsOf(), hp_potion_pct: 45 }, 8) }]) {
    const u = await save(reply);                                                   // keys.state: no reply from the app
    assert.equal(u.outcome.kind, "unverified");
    assert.equal((u.outcome as { unread?: boolean }).unread, true);
    assert.equal(u.stored, null);
    assert.deepEqual(u.sent.map((s) => s.cmd), [W.SAVE_CMD, W.STATE_CMD]);
    const t = S.outcomeText(u.outcome);
    assert.equal(t.baseline, "keep");                                             // nothing was read: the page keeps what it had
    assert.doesNotMatch(t.text, /Showing what is saved now/);
    assert.doesNotMatch(t.text, /nothing (was )?written|unchanged/i);              // the file WAS changed
    assert.match(t.text, /could not be confirmed .*could not be read\. Close this page and open it again to see your saved keys - check them before you start farming\./);
  }
  // the page: the stored set and the draft stay as they were (no baseline from an unanswered re-read)
  const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
  const s0 = { ...P.initialKeysState(M.MOCK_PAGE, saved, R), draft };
  const s1 = P.keysReducer(P.keysReducer(s0, { type: "save/start" }), { type: "save/done", outcome: { kind: "unverified", reason, unread: true }, stored: null });
  assert.equal(s1.saved, saved);
  assert.equal(s1.draft, draft);
});

test("Save: a revision refusal (stored_rev) is checked: the page's earlier save landed, or changed in another place", async () => {
  const rev = rejected({ outcome: "refused", code: "revision", reason: "the keys were changed in another place", stored_rev: 8 });
  const landed = await save(rev, stateStep(asState(draft, 8)));
  assert.deepEqual(landed.outcome, { kind: "verified", rev: 8, afterCheck: true, earlier: true });
  assert.equal(landed.checking, 1);
  const elsewhere = await save(rejected({ outcome: "refused", code: "revision", reason: "r", stored_rev: 9 }), stateStep(asState(K.draftOf(M.MOCK_ELSEWHERE), 9)));
  assert.deepEqual(elsewhere.outcome, { kind: "changed_elsewhere", rev: 9 });
  assert.equal(elsewhere.stored, null);                                            // nothing replaces the baseline: "Load the saved keys"
  assert.equal(S.outcomeText(elsewhere.outcome).action, "load");
  // stored_rev equal to the base is an ordinary refusal (no check)
  assert.equal((await save(rejected({ outcome: "refused", code: "keys", reason: "r", stored_rev: 7 }))).outcome.kind, "refused");
});

test("Save: failed: ..., no reply, non-JSON or another outcome are UNKNOWN: 'Checking what is saved...', and keys.state decides", async () => {
  for (const reply of [{ ok: false, detail: "failed: KeyError" }, { ok: false, detail: "no reply from the app" }, { ok: true, detail: "saved" },
    { ok: true, detail: JSON.stringify({ outcome: "written" }) }, { ok: false, detail: "too many commands" }]) {
    const yes = await save(reply, stateStep(asState(draft, 8)));
    assert.deepEqual([yes.outcome, yes.checking], [{ kind: "verified", rev: 8, afterCheck: true }, 1], reply.detail);
    assert.deepEqual(yes.sent.map((s) => [s.cmd, s.timeoutMs]), [[W.SAVE_CMD, 10000], [W.STATE_CMD, 10000]]);
    assert.equal((await save(reply, stateStep(statePush()))).outcome.kind, "unchanged", reply.detail);
    assert.equal((await save(reply, stateStep(asState(K.withItem(draft, "KeyQ", "haste"), 8)))).outcome.kind, "changed", reply.detail);
  }
  // no answer to the check either (a timeout, a refusal, an accepted reply without its push): nothing is confirmed
  for (const st of [null, { reply: { ok: false, detail: "open a map first" } }, { reply: { ok: true, detail: "state sent" } }]) {
    const s = await save({ ok: false, detail: "no reply from the app" }, st);
    assert.deepEqual(s.outcome, { kind: "silent" });
    assert.equal(S.outcomeText(s.outcome).text, "The bot does not answer. Nothing is confirmed; your changes are kept on this page.");
    assert.equal(s.stored, null);
  }
});

test("Save: the pinned pre-handler refusals and the page's own are 'nothing written', with no check", async () => {
  for (const t of ["command not allowed: keys.save", "open a map first", "a question is open - answer it first", "too long", "could not send"]) {
    const r = await save({ ok: false, detail: t });
    assert.deepEqual([r.outcome, r.sent.length, r.checking], [{ kind: "refused", reason: t }, 1, 0], t);
    assert.match(S.outcomeText(r.outcome).text, /Nothing was written/);
  }
});

test("Save: next_rev after an unreadable file (-1) is 1, never 0; the save starts from base -1", async () => {
  const unreadable = { ...M.MOCK_UNREADABLE };
  const d = K.draftOf(unreadable);
  const a = argsOf(d, -1);
  assert.equal(a.base_rev, -1);
  assert.deepEqual((await save({ ok: true, detail: verifiedText(a, 1) }, null, d, unreadable)).outcome, { kind: "verified", rev: 1 });
  assert.equal((await save({ ok: true, detail: verifiedText(a, 0) }, stateStep(statePush()), d, unreadable)).outcome.kind, "unverified");
  assert.deepEqual([S.nextRev(-1), S.nextRev(0), S.nextRev(7)], [1, 1, 8]);
});
