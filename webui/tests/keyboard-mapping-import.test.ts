/* Keyboard Mapping C-7, the page side of Import (KM_IMPORT_C7_CONTRACT.md "Page"; spec revision 3.3, 9.1 / 9.2 / 9.4):
   - the real backend over a FAKE bridge: keys.capture / keys.import_drop with args exactly {}, the `keys_import` push
     correlated by kind, source and seq, the 5 s picture wait after capture's ok:true, the bot's refusal reasons as sent,
     only PNG / JPEG data URLs shown, `cleared` forwarding; INV-67 (owner, 2026-12-10): no file source;
   - the reducer: `cleared` while a picture is shown -> "Choose the picture" with the contract's text;
   - the import flow (the provider's effects without React): drop on Cancel, Apply, the dialog's close and unmount,
     stale results;
   - the dialog rendered over the real backend: the Prepare text, the real picture as an <img>, no mock picture or text
     in the app, the refusal and cleared texts; the mock stand-in only with the preview's provider.
   No bridge, no Python process, no key, no file. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const RB = await import("../src/features/keyboard-mapping/state/realBindings.ts");
const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
const F = await import("../src/features/keyboard-mapping/state/importFlow.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");

type Reply = { ok: boolean; detail: string };
type Step = { push?: unknown[]; reply: Reply | null };
const OK: Reply = { ok: true, detail: "ok" };
/** a real 1 x 1 PNG */
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
const NOTICE = "Automatic suggestions are not available yet. Choose each key's item yourself while you look at the picture.";
const pic = (seq: number, source = "game", extra: Record<string, unknown> = {}) => ({ kind: "picture", seq, source,
  label: source === "game" ? "Game window, 14:05:09" : "Screenshot file, 1600 x 1200", width: 1600, height: 1200, image: PNG, notice: NOTICE, ...extra });
const flush = () => new Promise<void>((r) => setImmediate(r));

/** A fake bridge: each send is answered by `respond` (pushes on keys_import first, then the reply, as Python does; a null
    reply stays pending until `reply()`); `push` delivers a keys_import message at any time; every send is recorded. */
function fakeIo() {
  const subs = new Map<string, Set<(p: unknown) => void>>();
  const sent: { cmd: string; args: Record<string, unknown>; timeoutMs: number }[] = [];
  const pending: ((r: Reply) => void)[] = [];
  const push = (p: unknown) => { for (const cb of [...(subs.get(RB.IMPORT_CHANNEL) ?? [])]) cb(p); };
  const f = {
    respond: (_cmd: string): Step => ({ reply: OK }),
    sent, push,
    listeners: () => subs.get(RB.IMPORT_CHANNEL)?.size ?? 0,
    reply: (r: Reply) => pending.shift()!(r),
    io: {
      subscribe(channel: string, cb: (p: unknown) => void) {
        if (!subs.has(channel)) subs.set(channel, new Set());
        subs.get(channel)!.add(cb);
        return () => { subs.get(channel)?.delete(cb); };
      },
      send(cmd: string, args: Record<string, unknown>, timeoutMs: number): Promise<Reply> {
        sent.push({ cmd, args, timeoutMs });
        const s = f.respond(cmd);
        for (const p of s.push ?? []) push(p);
        return s.reply ? Promise.resolve(s.reply) : new Promise<Reply>((res) => pending.push(res));
      },
    },
  };
  return f;
}
/** a promise's value once settled, else "pending" */
function watch<T>(p: Promise<T>) { const w = { v: "pending" as T | "pending" }; void p.then((x) => { w.v = x; }); return w; }

// ------------------------------------------------------------------------------------------------ the real backend
test("realBackend offers Import; capture sends keys.capture with args exactly {} and takes the picture pushed before its reply", async () => {
  const f = fakeIo();
  f.respond = () => ({ push: [pic(1)], reply: { ok: true, detail: "picture held" } });
  const b = RB.realBackend(f.io);
  assert.equal(b.importAvailable, true);
  assert.deepEqual(await b.capture(), { ok: true, label: "Game window, 14:05:09", image: PNG, width: 1600, height: 1200, suggestions: false, notice: NOTICE });
  assert.deepEqual(f.sent, [{ cmd: "keys.capture", args: {}, timeoutMs: RB.IMPORT_REPLY_MS }]);
  assert.equal(Object.keys(f.sent[0].args).length, 0);
  assert.equal(f.listeners(), 0);                                             // nothing left subscribed
  // no notice pushed: none shown (Level 1's own words); cells are never taken from a picture push (only keys.scan's)
  f.respond = () => ({ push: [pic(2, "game", { notice: undefined, suggestions: true, cells: [{ code: "KeyQ", status: "found", item: "haste" }] })], reply: OK });
  const r = await b.capture();
  assert.ok(r.ok);
  if (r.ok) { assert.equal(r.notice, null); assert.equal(r.suggestions, true); assert.equal("cells" in r, false); }
});

test("capture: after ok:true the picture may still come, within 5 s; none in 5 s is the page's error; nothing stays subscribed", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  const late = watch(b.capture());
  await flush();
  t.mock.timers.tick(4_900); await flush();
  assert.equal(late.v, "pending");
  f.push(pic(3)); await flush();
  assert.equal((late.v as { ok: boolean }).ok, true);
  const none = watch(b.capture());
  await flush();
  t.mock.timers.tick(RB.PICTURE_WAIT_MS - 1); await flush();
  assert.equal(none.v, "pending");
  t.mock.timers.tick(1); await flush();
  assert.deepEqual(none.v, { ok: false, error: RB.PICTURE_LATE });
  assert.equal(f.listeners(), 0);
  assert.equal(RB.PICTURE_WAIT_MS, 5000);
});

test("the bot's refusal reasons are the page's texts as sent; a picture pushed with a refusal is not taken", async () => {
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  for (const reason of ["stop farming first", "the bot has no current game picture", "answer the open question first", "open a map first"]) {
    f.respond = () => ({ push: [pic(f.sent.length + 10)], reply: { ok: false, detail: reason } });
    assert.deepEqual(await b.capture(), { ok: false, error: reason });
  }
  // the bridge's own "no reply" is a refusal too
  f.respond = () => ({ reply: { ok: false, detail: "no reply from the app" } });
  assert.deepEqual(await b.capture(), { ok: false, error: "no reply from the app" });
  assert.equal(f.listeners(), 0);
});

test("correlation: the other source, an older seq, a message without seq or kind are not taken", async () => {
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  const off = b.cleared(() => undefined);                                     // the provider's listener: it sees every seq
  f.push({ kind: "cleared", seq: 7, reason: "dropped" });
  f.respond = () => ({ push: [
    pic(6, "game", { label: "older" }), pic(7, "game", { label: "same seq" }), pic(8, "file", { label: "the file's" }),
    { kind: "picture", seq: "9", source: "game", label: "seq not an integer", width: 1, height: 1, image: PNG },
    { seq: 9, source: "game", label: "no kind" }, { kind: "picture", seq: 9, label: "no source", width: 1, height: 1, image: PNG },
    pic(10, "game", { label: "this one" }), pic(11, "game", { label: "after it" }),
  ], reply: OK });
  const r = await b.capture();
  assert.ok(r.ok);
  if (r.ok) assert.equal(r.label, "this one");
  off();
  assert.equal(f.listeners(), 0);
});

test("only a PNG or JPEG data URL with a size and a label is shown; anything else is the page's 'could not be shown'", async () => {
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  const JPEG = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQ==";
  let seq = 0;
  f.respond = () => ({ push: [pic(++seq, "game", { image: JPEG })], reply: OK });
  assert.equal(((await b.capture()) as { image: string }).image, JPEG);
  for (const bad of [{ image: "http://example.invalid/x.png" }, { image: "data:image/svg+xml;base64,PHN2Zz4=" }, { image: "javascript:alert(1)" },
    { image: "data:image/png;base64,abc def" }, { image: `${PNG}"><script>` }, { image: "data:image/png,raw" }, { image: null }, { image: 7 },
    { width: 0 }, { height: "600" }, { width: 1.5 }, { label: "" }, { label: null }]) {
    f.respond = () => ({ push: [pic(++seq, "game", bad)], reply: OK });
    assert.deepEqual(await b.capture(), { ok: false, error: RB.PICTURE_UNUSABLE }, JSON.stringify(bad));
  }
});

test("INV-67: no file source - the backend has no importFile, keys.import_file is never sent, file messages are not taken", async () => {
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  assert.equal("importFile" in b, false);
  assert.equal("IMPORT_FILE_CMD" in RB, false);
  // a picture from another source, a cancelled or a refused message (the removed file flow's) is not a capture's result
  f.respond = () => ({ push: [pic(30, "file"), { kind: "cancelled", seq: 31 }, { kind: "refused", seq: 32, source: "game", error: "x" }, pic(33)], reply: OK });
  const r = await b.capture();
  assert.ok(r.ok);
  if (r.ok) assert.equal(r.label, "Game window, 14:05:09");
  assert.equal(RB.decodeImport({ kind: "cancelled", seq: 1 }), null);
  assert.equal(RB.decodeImport({ kind: "refused", seq: 2, source: "file", error: "x" }), null);
  assert.ok(f.sent.every((x) => x.cmd !== "keys.import_file"));
  // the app's code names no file source any more (the dialog, the flow, the backend)
  for (const file of ["dialogs/ImportDialog.tsx", "state/importFlow.ts", "state/realBindings.ts", "state/keysPage.ts", "state/keysPageStore.tsx"]) {
    const src = fs.readFileSync(new URL(`../src/features/keyboard-mapping/${file}`, import.meta.url), "utf8");
    assert.doesNotMatch(src, /importFile|"keys\.import_file"|Open a screenshot file|picture\("file"\)|source === "file"/, file);
  }
});

// ------------------------------------------------------------------------------------------------ C-9: keys.scan
const CELLS = [{ code: "KeyQ", status: "found", item: "haste" }, { code: "KeyW", status: "check", candidates: ["red_potion", "orange_potion"] },
  { code: "KeyE", status: "empty" }];
const scanMsg = (seq: number, picture: number, extra: Record<string, unknown> = {}) =>
  ({ kind: "scan", seq, picture, status: "done", cells: CELLS, notice: null, ms: 40, ...extra });

test("C-9 decodeImport: a scan's cells only when EVERY cell is well formed; otherwise Level 1 with the bot's notice", () => {
  assert.deepEqual(RB.decodeImport(scanMsg(5, 4)), { kind: "scan", seq: 5, picture: 4, scan: { ok: true, cells: CELLS } });
  const bad = [[...CELLS, { code: "KeyR", status: "found" }], [...CELLS, { code: "KeyR", status: "guess", item: "x" }],
    [{ code: "", status: "empty" }], [{ code: "KeyR", status: "check", candidates: [1] }], [], "cells"];
  for (const cells of bad) assert.deepEqual(RB.decodeImport(scanMsg(5, 4, { cells })), { kind: "scan", seq: 5, picture: 4, scan: { ok: false, notice: F.SCAN_FAILED } });
  for (const status of ["not_found", "cut_off", "failed", "cancelled"]) {
    assert.deepEqual(RB.decodeImport(scanMsg(6, 4, { status, cells: null, notice: `why ${status}` })),
      { kind: "scan", seq: 6, picture: 4, scan: { ok: false, notice: `why ${status}` } });
  }
  // cells on a status other than done are never taken
  assert.deepEqual(RB.decodeImport(scanMsg(7, 4, { status: "failed", notice: "" })).scan, { ok: false, notice: F.SCAN_FAILED });
  for (const x of [{ status: "maybe" }, { picture: "4" }, { picture: undefined }]) assert.equal(RB.decodeImport(scanMsg(8, 4, x)), null);
});

test("C-9 scan sends keys.scan {} and takes the first scan naming the picture this backend gave the page", async () => {
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  f.respond = () => ({ push: [pic(10, "game", { suggestions: true, notice: null })], reply: OK });
  const shot = await b.capture();
  assert.ok(shot.ok && shot.suggestions);
  f.respond = () => ({ push: [scanMsg(11, 9, { cells: [{ code: "KeyA", status: "empty" }] }), scanMsg(12, 10)], reply: { ok: true, detail: "scan started" } });
  assert.deepEqual(await b.scan!(), { ok: true, cells: CELLS });                  // another picture's scan is not taken
  assert.deepEqual(f.sent.at(-1), { cmd: "keys.scan", args: {}, timeoutMs: RB.IMPORT_REPLY_MS });
  // the result may come after the reply (the scan runs off the Qt thread)
  f.respond = () => ({ reply: OK });
  const w = watch(b.scan!());
  await flush();
  assert.equal(w.v, "pending");
  f.push(scanMsg(13, 10, { status: "not_found", cells: null, notice: "not found" })); await flush();
  assert.deepEqual(w.v, { ok: false, notice: "not found" });
  // a refusal is Level 1 with the page's notice; nothing stays subscribed; capture's picture is still the held one
  f.respond = () => ({ reply: { ok: false, detail: "automatic suggestions are not available for this game" } });
  assert.deepEqual(await b.scan!(), { ok: false, notice: F.SCAN_FAILED });
  assert.equal(f.listeners(), 0);
  assert.equal(RB.SCAN_CMD, "keys.scan");
});

test("C-9 scan: no result within SCAN_WAIT_MS after ok:true is Level 1, never a wait forever", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  f.respond = () => ({ push: [pic(20, "game", { suggestions: true })], reply: OK });
  await b.capture();
  f.respond = () => ({ reply: OK });
  const w = watch(b.scan!());
  await flush();
  t.mock.timers.tick(RB.SCAN_WAIT_MS - 1); await flush();
  assert.equal(w.v, "pending");
  t.mock.timers.tick(1); await flush();
  assert.deepEqual(w.v, { ok: false, notice: F.SCAN_FAILED });
  assert.equal(f.listeners(), 0);
  assert.ok(RB.SCAN_WAIT_MS > 22_000);                                              // the bot gives up after 20 + 2 s
});

test("C-9 pageDataOf: suggestions only where keys.state says this client has scan data", () => {
  const view = { stored: M.MOCK_SAVED, status: { attack: "on", hp_potion: "on", mp_potion: "not_authorized" }, rules: M.MOCK_PAGE.rules,
    profile: true, running: false, differing: [] } as never;
  const host = { connected: true, client: "cosmic" as const, calibrated: true };
  assert.equal(RB.pageDataOf({ ...(view as object), suggestions: true } as never, M.MOCK_RECEIVED, host).suggestions, true);
  assert.equal(RB.pageDataOf({ ...(view as object), suggestions: false } as never, M.MOCK_RECEIVED, host).suggestions, false);
});

test("drop sends keys.import_drop {}; `cleared` reaches the page only for the picture this backend gave it, not after its own drop", async () => {
  const f = fakeIo();
  const b = RB.realBackend(f.io);
  const got: string[] = [];
  const off = b.cleared((r) => got.push(r));
  f.push({ kind: "cleared", seq: 1, reason: "timeout" });                       // no picture given yet
  let seq = 1;
  f.respond = (cmd) => (cmd === RB.CAPTURE_CMD ? { push: [pic(++seq)], reply: OK } : { reply: OK });
  await b.capture();                                                            // seq 2
  f.push({ kind: "cleared", seq: ++seq, reason: "timeout" });                   // 3: cleared
  f.push({ kind: "cleared", seq: ++seq, reason: "map" });                       // 4: nothing shown any more
  assert.deepEqual(got, ["timeout"]);
  await b.capture();                                                            // 5
  b.drop();
  assert.deepEqual(f.sent.at(-1), { cmd: "keys.import_drop", args: {}, timeoutMs: RB.IMPORT_REPLY_MS });
  f.push({ kind: "cleared", seq: 6, reason: "dropped" });                       // its own drop: the dialog is gone already
  seq = 6;
  await b.capture();                                                            // 7
  f.push({ kind: "cleared", seq: 6, reason: "dropped" });                       // older than the picture shown
  f.push({ kind: "cleared", seq: 8, reason: "map" });
  f.push({ kind: "cleared", seq: 9, reason: "odd" });
  assert.deepEqual(got, ["timeout", "map"]);
  off();
  assert.equal(f.listeners(), 0);
});

// ------------------------------------------------------------------------------------------------ the reducer
const start = (page = M.MOCK_PAGE) => P.initialKeysState(page, M.MOCK_SAVED, M.MOCK_RECEIVED);
const PICTURE = { type: "import/picture", source: "game", label: "Game window, 14:05:09", image: PNG, width: 1600, height: 1200, cells: null, notice: NOTICE } as const;
const run = (s: ReturnType<typeof start>, ...a: Parameters<typeof P.keysReducer>[1][]) => a.reduce(P.keysReducer, s);

test("reducer: the picture with its image and size; Level 1 starts from the draft (nothing pre-selected); cleared -> 'Choose the picture'", () => {
  let s = run(start(), { type: "import/open" }, PICTURE);
  assert.deepEqual(s.importing!.picture, { source: "game", label: "Game window, 14:05:09", image: PNG, width: 1600, height: 1200 });
  assert.equal(s.importing!.step, "level1");
  assert.equal(s.importing!.review, null);
  assert.deepEqual(s.importing!.items, s.draft.items);                          // the draft's own labels, nothing added
  assert.equal(s.importing!.selected, null);
  s = run(s, { type: "item", target: "import", code: "KeyQ", id: "haste" }, { type: "import/select", code: "KeyQ" },
    { type: "picker/open", target: "import", code: "KeyW" });
  const before = s.draft, picks = s.importing!.items;
  const c = P.keysReducer(s, { type: "import/cleared", reason: "timeout" });
  assert.equal(c.importing!.step, "source");
  assert.equal(c.importing!.picture, null);                                     // the page's copy is gone
  assert.equal(c.importing!.review, null);
  assert.deepEqual(c.importing!.items, picks);                                  // review M4: the picks are kept,
  assert.equal(c.importing!.items.KeyQ, "haste");
  assert.equal(c.importing!.selected, "KeyQ");                                  // and the selected key
  assert.equal(c.importing!.cleared, "The picture was cleared (it was kept for 10 minutes). Choose it again.");
  assert.equal(c.picker, null);
  assert.equal(c.draft, before);                                                // nothing applied
  for (const [reason, words] of [["dropped", "it was dropped"], ["map", "the map changed"], ["timeout", "it was kept for 10 minutes"],
    ["", "by the bot"], ["constructor", "by the bot"]]) {
    assert.equal(P.clearedText(reason), `The picture was cleared (${words}). Choose it again.`);
  }
  // a new request clears the message, as does an error
  assert.equal(P.keysReducer(c, { type: "import/busy", source: "game" }).importing!.cleared, null);
  assert.equal(P.keysReducer(c, { type: "import/error", source: "game", error: "x" }).importing!.cleared, null);
});

test("reducer (review M4): after a clear the next picture continues from the kept picks; Apply applies them; Cancel drops them", () => {
  const s = run(start(), { type: "import/open" }, PICTURE, { type: "item", target: "import", code: "KeyQ", id: "haste" },
    { type: "item", target: "import", code: "KeyW", id: "dark_sight" }, { type: "import/select", code: "KeyW" },
    { type: "import/cleared", reason: "map" });
  assert.equal(s.draft.items.KeyQ, M.MOCK_SAVED.items.KeyQ);                    // nothing applied by the clear
  // a refused request keeps them too; the next picture starts from them, not from the draft
  const again = run(s, { type: "import/busy", source: "game" }, { type: "import/error", source: "game", error: "x" },
    { type: "import/busy", source: "game" }, PICTURE);
  assert.equal(again.importing!.step, "level1");
  assert.deepEqual(again.importing!.items, s.importing!.items);
  assert.equal(again.importing!.selected, "KeyW");
  assert.equal(again.importing!.kept, false);
  const applied = P.keysReducer(again, { type: "import/apply" });
  assert.equal(applied.draft.items.KeyQ, "haste");
  assert.equal(applied.draft.items.KeyW, "dark_sight");
  assert.equal(applied.importing, null);
  assert.equal(P.keysReducer(s, { type: "import/cancel" }).importing, null);    // Cancel: nothing kept, nothing applied
  assert.equal(P.keysReducer(s, { type: "import/cancel" }).draft, s.draft);
  // a fresh import (and "Back") starts from the draft again
  const fresh = run(start(), { type: "import/open" }, PICTURE);
  assert.deepEqual(fresh.importing!.items, fresh.draft.items);
  const back = run(again, { type: "import/back" }, PICTURE);
  assert.deepEqual(back.importing!.items, back.draft.items);
  assert.equal(back.importing!.selected, null);
});

test("reducer: `cleared` with no picture shown changes nothing (source step, busy, no dialog)", () => {
  const open = P.keysReducer(start(), { type: "import/open" });
  assert.equal(P.keysReducer(open, { type: "import/cleared", reason: "map" }), open);
  const busy = P.keysReducer(open, { type: "import/busy", source: "game" });
  assert.equal(P.keysReducer(busy, { type: "import/cleared", reason: "map" }), busy);
  const none = start();
  assert.equal(P.keysReducer(none, { type: "import/cleared", reason: "map" }), none);
  const back = run(start(), { type: "import/open" }, PICTURE, { type: "import/back" });
  assert.equal(P.keysReducer(back, { type: "import/cleared", reason: "map" }), back);
});

// ------------------------------------------------------------------------------------------------ the import flow
/** a backend whose capture waits for the test; drop and the cleared listener are counted */
function fakeBackend() {
  const calls = { drop: 0, capture: 0, scan: 0 };
  const open: ((r: unknown) => void)[] = [];
  let listener: ((reason: string) => void) | null = null;
  const backend = {
    importAvailable: true,
    save: async () => null, state: async () => null,
    capture: () => { calls.capture++; return new Promise((r) => open.push(r)); },
    scan: () => { calls.scan++; return new Promise((r) => open.push(r)); },
    drop: () => { calls.drop++; },
    cleared: (cb: (reason: string) => void) => { listener = cb; return () => { listener = null; }; },
  };
  return { backend, calls, settle: (r: unknown) => open.shift()!(r), clear: (reason: string) => listener?.(reason), listening: () => listener !== null };
}
const SHOT = { ok: true, label: "Game window, 14:05:09", image: PNG, width: 1600, height: 1200, suggestions: false, notice: NOTICE };

/** KeysPageProvider without React: its reducer, and its two effects (flow.open after every change; listen / left) */
function host(page = M.MOCK_PAGE) {
  const fb = fakeBackend();
  let s = start(page);
  const flow = F.createImportFlow(fb.backend as never, (a) => { s = P.keysReducer(s, a); flow.open(s.importing !== null); }, () => s);
  flow.open(s.importing !== null);
  const off = flow.listen();
  const dispatch = (a: Parameters<typeof P.keysReducer>[1]) => { s = P.keysReducer(s, a); flow.open(s.importing !== null); };
  return { ...fb, flow, dispatch, get s() { return s; }, set s(v) { s = v; }, unmount: () => { off(); flow.left(); } };
}

test("flow: Cancel drops the picture once and changes nothing; the busy state's Cancel too", async () => {
  const h = host();
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  assert.equal(h.s.importing!.busy, "game");
  h.settle(SHOT); await flush();
  assert.equal(h.s.importing!.picture!.image, PNG);
  assert.equal(h.calls.drop, 0);
  h.dispatch({ type: "import/cancel" });                                      // closeImport(false): Cancel, the X, Escape
  assert.equal(h.s.importing, null);
  assert.equal(h.calls.drop, 1);
  assert.ok(K.sameKeys(h.s.draft, M.MOCK_SAVED));
  // Cancel while the picture is still being taken (busy): dropped too; the late picture is not shown and is dropped again
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  assert.equal(h.s.importing!.busy, "game");
  h.dispatch({ type: "import/cancel" });
  assert.equal(h.calls.drop, 2);
  h.settle(SHOT); await flush();
  assert.equal(h.s.importing, null);
  assert.equal(h.calls.drop, 3);
});

test("flow: Apply changes the DRAFT only and drops the picture; an Apply refused while editing is blocked keeps both", async () => {
  const h = host();
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle(SHOT); await flush();
  h.dispatch({ type: "item", target: "import", code: "KeyQ", id: "haste" });
  h.dispatch({ type: "item", target: "import", code: "F12", id: "haste" });   // F12 never gets a label
  h.dispatch({ type: "import/apply" });
  assert.equal(h.s.importing, null);
  assert.equal(h.calls.drop, 1);
  assert.equal(h.s.draft.items.KeyQ, "haste");
  assert.equal(h.s.draft.items.F12, undefined);
  assert.equal(h.s.saved, M.MOCK_SAVED);                                       // nothing saved: Save writes
  assert.deepEqual([h.s.draft.attack_key, h.s.draft.hp_potion_key], [M.MOCK_SAVED.attack_key, M.MOCK_SAVED.hp_potion_key]);
  // a run started meanwhile: Apply is refused by the reducer, the dialog and its picture stay, nothing is dropped
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle(SHOT); await flush();
  h.dispatch({ type: "page", page: { running: true } });
  h.dispatch({ type: "import/apply" });
  assert.notEqual(h.s.importing, null);
  assert.equal(h.calls.drop, 1);
});

test("flow: leaving the editor with the dialog open drops the picture; with it closed, nothing; a result after leaving is dropped", async () => {
  const h = host();
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle(SHOT); await flush();
  h.unmount();
  assert.equal(h.calls.drop, 1);
  assert.equal(h.listening(), false);                                          // the cleared listener is gone
  const closed = host();
  closed.dispatch({ type: "import/open" });
  closed.dispatch({ type: "import/cancel" });
  closed.unmount();
  assert.equal(closed.calls.drop, 1);                                          // the Cancel's only
  const away = host();
  away.dispatch({ type: "import/open" });
  away.flow.picture("game");
  away.unmount();
  assert.equal(away.calls.drop, 1);
  away.settle(SHOT); await flush();
  assert.equal(away.calls.drop, 2);
});

test("flow: a stale result never reaches a new dialog; a refusal -> its error; cleared -> 'Choose the picture'", async () => {
  const h = host();
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.dispatch({ type: "import/cancel" });
  h.dispatch({ type: "import/open" });                                         // a new dialog, nothing chosen yet
  h.settle(SHOT); await flush();
  assert.equal(h.s.importing!.picture, null);                                  // not shown in the new dialog
  assert.equal(h.calls.drop, 1);                                               // the new dialog's close drops it
  h.flow.picture("game");
  h.settle({ ok: false, error: "the bot has no current game picture" }); await flush();
  assert.deepEqual(h.s.importing!.error, { source: "game", text: "the bot has no current game picture" });
  h.flow.picture("game");
  h.settle(SHOT); await flush();
  h.clear("map");
  assert.equal(h.s.importing!.step, "source");
  assert.equal(h.s.importing!.cleared, "The picture was cleared (the map changed). Choose it again.");
  assert.equal(h.calls.drop, 1);                                               // the bot cleared it: no drop needed
});

test("C-9 flow: a scannable picture waits for the scan ('scan' busy), then the review; nothing is applied or ticked uncertain", async () => {
  const h = host();
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle({ ...SHOT, suggestions: true, notice: null }); await flush();
  assert.equal(h.calls.scan, 1);
  assert.deepEqual([h.s.importing!.step, h.s.importing!.busy, h.s.importing!.picture], ["source", "scan", null]);
  h.settle({ ok: true, cells: M.MOCK_SCAN }); await flush();
  const im = h.s.importing!;
  assert.deepEqual([im.step, im.busy, im.picture!.image], ["review", null, PNG]);
  assert.ok(im.review!.rows.every((r) => r.status !== "check" || !r.ticked));
  assert.ok(im.review!.roles.every((r) => !r.use));
  assert.ok(K.sameKeys(h.s.draft, M.MOCK_SAVED));                              // nothing applied before Apply
});

test("C-9 flow: no scan data, a picture the bot cannot scan or a backend without scan -> Level 1 with the bot's notice", async () => {
  // the picture offers suggestions (so it carries no notice) but keys.state says this client has none: the bot's text
  for (const [page, shot, notice] of [[{ ...M.MOCK_PAGE, suggestions: false }, { ...SHOT, suggestions: true, notice: null }, F.NO_SUGGESTIONS],
                                      [M.MOCK_PAGE, SHOT, SHOT.notice]] as const) {
    const h = host(page);
    h.dispatch({ type: "import/open" });
    h.flow.picture("game");
    h.settle(shot); await flush();
    assert.equal(h.calls.scan, 0);
    assert.deepEqual([h.s.importing!.step, h.s.importing!.notice], ["level1", notice]);
  }
  assert.equal(F.NO_SUGGESTIONS, NOTICE);                                       // the bot's own Level 1 text
  const h = host();
  delete (h.backend as { scan?: unknown }).scan;
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle({ ...SHOT, suggestions: true, notice: null }); await flush();
  assert.deepEqual([h.s.importing!.step, h.s.importing!.notice], ["level1", F.NO_SUGGESTIONS]);
});

test("C-9 flow: a failed scan is Level 1 with its notice; a scan answered after Cancel, a clear or a newer picture is not shown", async () => {
  const h = host();
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle({ ...SHOT, suggestions: true, notice: null }); await flush();
  h.settle({ ok: false, notice: "The key settings window was not found." }); await flush();
  assert.deepEqual([h.s.importing!.step, h.s.importing!.notice, h.s.importing!.review], ["level1", "The key settings window was not found.", null]);
  // Cancel while scanning: the picture is dropped (the bot cancels its scan); the late answer is not shown
  h.dispatch({ type: "import/cancel" });
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle({ ...SHOT, suggestions: true, notice: null }); await flush();
  const drops = h.calls.drop;
  h.dispatch({ type: "import/cancel" });
  assert.equal(h.calls.drop, drops + 1);
  h.settle({ ok: true, cells: M.MOCK_SCAN }); await flush();
  assert.equal(h.s.importing, null);
  // the bot cleared the picture while scanning: back to 'Choose the picture'; the late answer changes nothing
  h.dispatch({ type: "import/open" });
  h.flow.picture("game");
  h.settle({ ...SHOT, suggestions: true, notice: null }); await flush();
  h.dispatch({ type: "import/cleared", reason: "map" });
  assert.deepEqual([h.s.importing!.step, h.s.importing!.busy, h.s.importing!.picture], ["source", null, null]);
  assert.equal(h.s.importing!.cleared, P.clearedText("map"));
  h.settle({ ok: true, cells: M.MOCK_SCAN }); await flush();
  assert.deepEqual([h.s.importing!.step, h.s.importing!.review], ["source", null]);
  // a newer picture while the first is scanned: only the newer one's scan counts
  h.flow.picture("game");
  h.settle({ ...SHOT, suggestions: true, notice: null }); await flush();         // picture 1 -> scanning
  h.flow.picture("game");                                                       // a newer request
  h.settle({ ok: true, cells: M.MOCK_SCAN }); await flush();                   // picture 1's scan: stale
  assert.equal(h.s.importing!.review, null);
  // a rejected scan promise: Level 1 with the page's own notice
  const g = host();
  (g.backend as { scan: () => Promise<never> }).scan = () => Promise.reject(new Error("bridge gone"));
  g.dispatch({ type: "import/open" });
  g.flow.picture("game");
  g.settle({ ...SHOT, suggestions: true, notice: null }); await flush();
  assert.deepEqual([g.s.importing!.step, g.s.importing!.notice], ["level1", F.SCAN_FAILED]);
});

test("the provider drives the flow: one per backend, open() after every change, listen() and left() in one effect; Apply / Cancel only dispatch", () => {
  const store = fs.readFileSync(new URL("../src/features/keyboard-mapping/state/keysPageStore.tsx", import.meta.url), "utf8");
  assert.match(store, /const flow = useMemo\(\(\) => createImportFlow\(backend, dispatch, \(\) => ref\.current\), \[backend\]\);/);
  assert.match(store, /useEffect\(\(\) => \{ flow\.open\(importOpen\); \}, \[flow, importOpen\]\);/);
  assert.match(store, /useEffect\(\(\) => \{ const off = flow\.listen\(\); return \(\) => \{ off\(\); flow\.left\(\); \}; \}, \[flow\]\);/);
  assert.match(store, /const closeImport = useCallback\(\(apply: boolean\) => dispatch\(\{ type: apply \? "import\/apply" : "import\/cancel" \}\), \[\]\);/);
  assert.doesNotMatch(store, /backend\.drop\(\)/);                             // the drop follows the close (flow.open)
  // the dialog's own close is the same Cancel
  const dialog = fs.readFileSync(new URL("../src/features/keyboard-mapping/dialogs/ImportDialog.tsx", import.meta.url), "utf8");
  assert.match(dialog, /const cancel = \(\) => closeImport\(false\);/);
  assert.match(dialog, /<Dialog title="Import keys from the game" onClose=\{cancel\}/);
});

// ------------------------------------------------------------------------------------------------ the dialog rendered
const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&quot;/g, "\"").replace(/&amp;/g, "&");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const dialogOf = (h: string) => h.slice(h.indexOf('role="dialog"'));

test("render: Prepare in the app: the contract's text with no placeholder, the one source, the schematic examples; no mock wording", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const d = dialogOf(c["km import, source"]);
  assert.match(text(d), /In the game, open the key settings window\. Keep the whole window visible\./);
  assert.doesNotMatch(d, /[‹›]|menu path|A-6/);
  assert.match(text(d), /Use the game window now/);
  assert.doesNotMatch(text(d), /screenshot file|from file|From PC/i);                 // INV-67
  assert.match(text(d), /Correct The whole key settings window, nothing over it .*Incorrect Cut off, or covered by another window/);
  assert.match(text(d), /The picture stays in memory and is dropped when you close this dialog\./);
  for (const k of ["km import, source", "km import, level 1", "km import, cleared", "km import, no image", "km import, game refused"]) {
    assert.doesNotMatch(dec(dialogOf(c[k])).replace(/km-mock-pic/g, ""), /mock|placeholder/i, k);
  }
});

test("render: Level 1 shows the real picture in the existing frame: an <img> with alt text and the held size, not draggable", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const d = dec(dialogOf(c["km import, level 1"]));
  const img = d.match(/<img [^>]*>/g) ?? [];
  assert.equal(img.length, 1);
  for (const a of [/src="data:image\/png;base64,iVBORw0KGgo="/, / width="800"/, / height="600"/, / alt="Your picture of the game's key settings window"/,
    / draggable="false"/]) assert.match(img[0], a);
  assert.match(d, /<figure class="km-mock-pic"><div class="km-mock-pic__frame"><div class="km-mock-pic__bar"><span class="km-mock-pic__name">Key settings<\/span>/);
  assert.match(d, /<figcaption><span class="km-mock-pic__label">Game window, 14:05:09<\/span><\/figcaption>/);
  assert.match(text(d), /Automatic suggestions are not available yet\. Choose each key's item yourself while you look at the picture\. Select a key, then choose what the picture shows on it\./);
  assert.doesNotMatch(d, /km-board--mini/);                                    // no drawn stand-in in the app
  // the user's pick is listed for Apply; nothing is pre-selected before it
  assert.match(text(dialogOf(c["km import, level 1"])), /Apply to keys/);
  assert.doesNotMatch(text(dialogOf(c["km import, level 1"])), /Apply to keys \(\d+\)/);
  assert.match(text(dialogOf(c["km import, level 1, a key picked"])), /Apply to keys \(1\)/);
});

test("render: the cleared text at 'Choose the picture'; refusals as '<title>: <reason>.'; busy offers Cancel; no image = an empty frame", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const cl = dec(dialogOf(c["km import, cleared"]));
  assert.match(text(cl), /The picture was cleared \(it was kept for 10 minutes\)\. Choose it again\./);
  assert.doesNotMatch(cl, /<img /);
  assert.match(cl, /aria-current="step"><span class="km-isteps__n">2<\/span>Choose the picture/);
  assert.match(text(dialogOf(c["km import, game refused"])), /No game picture: stop farming first\./);
  const busy = dec(dialogOf(c["km import, busy game"]));
  assert.match(busy, /aria-busy="true"[^>]*>.*Taking the picture…/);
  const scanning = dec(dialogOf(c["km import, scanning"]));                         // C-9: the bot reads the keys
  assert.match(scanning, /aria-busy="true"[^>]*>.*Reading the keys…/);
  assert.match(scanning, /<button[^>]*disabled[^>]*class="km-source"|<button[^>]*class="km-source"[^>]*disabled/);
  const foot = busy.slice(busy.indexOf("ds-dialog__foot"));
  assert.match(foot, /<button[^>]*>(<[^>]+>)*Cancel/);
  // (the footer starts with the emergency stop since 2026-12-09: the Cancel button itself is checked)
  assert.doesNotMatch(foot.match(/<button[^>]*>(?=(<[^>]+>)*Cancel)/)![0], /disabled/);
  const none = dec(dialogOf(c["km import, no image"]));
  assert.doesNotMatch(none, /<img |km-board--mini|\(mock picture\)/);
  assert.match(none, /<span class="km-mock-pic__name">Key settings<\/span>/);
});

test("render: the mock picture and its texts appear only with the preview's stand-in (preview/main.tsx)", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const d = dec(dialogOf(c["km import, no image, preview stand-in"]));
  assert.match(d, /Key settings <span>\(mock picture\)<\/span>/);
  assert.match(d, /aria-label="Mock picture of the game's key settings window"/);
  const main = fs.readFileSync(new URL("../src/features/keyboard-mapping/preview/main.tsx", import.meta.url), "utf8");
  assert.match(main, /<PictureStandInContext\.Provider value=\{MOCK_PICTURE\}>/);
  // the app's code holds none of it: the texts live in preview/MockPicture.tsx only
  const dialog = fs.readFileSync(new URL("../src/features/keyboard-mapping/dialogs/ImportDialog.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(dialog, /"\(mock picture\)"|Mock picture of|\(mock picture\)<\/span>/);
  for (const f of ["src/App.tsx", "src/screens/keyboard.tsx", "src/screens/onboarding/steps.tsx"]) {
    assert.doesNotMatch(fs.readFileSync(new URL(`../${f}`, import.meta.url), "utf8"), /preview\/|MockPicture|PictureStandIn/, f);
  }
});
