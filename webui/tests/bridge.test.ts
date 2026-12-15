/* Bridge core and contract checks. Run: npm test (node --test, Node's built-in type stripping; no extra packages). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { CMD_PREFIX, createCommands, createHub, parsePayload } from "../src/bridge/core.ts";
import { normalizeApp, normalizeNotify, normalizePrompt, normalizePromptClosed } from "../src/bridge/contract.ts";
import { MAX_TOASTS, ToastStore } from "../src/bridge/toasts.ts";

function fakeTimers() {
  const pending = new Map<number, () => void>(); let n = 0;
  return {
    set: (f: () => void) => { pending.set(++n, f); return n; },
    clear: (t: unknown) => { pending.delete(t as number); },
    fireAll: () => { const fs = [...pending.values()]; pending.clear(); fs.forEach((f) => f()); },
    count: () => pending.size,
  };
}

test("hub: latest payload, replay, unsubscribe, bad names ignored", () => {
  const hub = createHub();
  const got: unknown[] = [];
  hub.push("app", { a: 1 });
  const off = hub.subscribe("app", (p) => got.push(p), { replay: true });
  hub.push("app", { a: 2 });
  off();
  hub.push("app", { a: 3 });
  assert.deepEqual(got, [{ a: 1 }, { a: 2 }]);
  assert.deepEqual(hub.latest("app"), { a: 3 });
  hub.push("Bad Name", 1); hub.push(42, 1); hub.push("", 1);
  assert.equal(hub.latest("Bad Name"), undefined);
});

test("hub: unknown channels are kept for later subscribers and otherwise ignored; a failing subscriber is isolated", () => {
  const errors: unknown[] = [];
  const hub = createHub((e) => errors.push(e));
  hub.push("calib", { step: 1 });                                  // nobody listens yet: no error
  const got: unknown[] = [];
  hub.subscribe("calib", () => { throw new Error("boom"); });
  hub.subscribe("calib", (p) => got.push(p), { replay: true });
  hub.push("calib", { step: 2 });
  assert.deepEqual(got, [{ step: 1 }, { step: 2 }]);
  assert.equal(errors.length, 1);
});

test("hub: clear forgets the payload and tells subscribers", () => {
  const hub = createHub(); const got: unknown[] = [];
  hub.push("snapshot", { seq: 1 });
  hub.subscribe("snapshot", (p) => got.push(p));
  hub.clear("snapshot"); hub.clear("snapshot");
  assert.equal(hub.latest("snapshot"), undefined);
  assert.deepEqual(got, [undefined]);
});

test("parsePayload: JSON text accepted, other strings kept", () => {
  assert.deepEqual(parsePayload('{"a":1}'), { a: 1 });
  assert.equal(parsePayload("hello"), "hello");
  assert.equal(parsePayload("{broken"), "{broken");
  const o = { a: 1 }; assert.equal(parsePayload(o), o);
});

test("commands: one console line per command, reply matched by id, others ignored", async () => {
  const lines: string[] = []; const t = fakeTimers();
  const c = createCommands((l) => lines.push(l), t);
  const p1 = c.send("map.choose", { id: "100040000" });
  const p2 = c.send("map.change");
  assert.equal(lines.length, 2);
  assert.ok(lines[0].startsWith(CMD_PREFIX));
  const m1 = JSON.parse(lines[0].slice(CMD_PREFIX.length)); const m2 = JSON.parse(lines[1].slice(CMD_PREFIX.length));
  assert.deepEqual(Object.keys(m1).sort(), ["args", "cmd", "id"]);
  assert.deepEqual(m1.args, { id: "100040000" }); assert.deepEqual(m2.args, {});
  c.reply({ id: 999, cmd: "x", ok: true, detail: "" });          // unknown id: ignored
  c.reply({ id: null, cmd: null, ok: false, detail: "malformed" });
  c.reply({ id: m2.id, cmd: "map.change", ok: false, detail: "stop farming first" });
  c.reply(JSON.stringify({ id: m1.id, cmd: "map.choose", ok: true, detail: "opening" }));
  assert.deepEqual(await p1, { id: m1.id, cmd: "map.choose", ok: true, detail: "opening" });
  assert.deepEqual(await p2, { id: m2.id, cmd: "map.change", ok: false, detail: "stop farming first" });
  assert.equal(c.pending(), 0); assert.equal(t.count(), 0);
});

test("commands: no reply means not done; too long is refused without sending", async () => {
  const lines: string[] = []; const t = fakeTimers();
  const c = createCommands((l) => lines.push(l), t);
  const p = c.send("farm.start");
  t.fireAll();
  const r = await p;
  assert.equal(r.ok, false); assert.equal(r.detail, "no reply from the app");
  const long = await c.send("logs.copy", { query: "x".repeat(3000) });
  assert.equal(long.ok, false); assert.equal(lines.length, 1);
});

test("contract: prompt normalization never invents a primary or destructive role", () => {
  const p = normalizePrompt({ id: "p1", kind: "confirm", title: "Start?", text: "t",
    buttons: [{ key: "go", label: "Start", role: "primary" }, { key: "x", label: "X", role: "weird" }, { key: "go", label: "dup" }, { label: "no key" }],
    default_key: "go", input: null, timeout_s: 30 });
  assert.ok(p);
  assert.deepEqual(p!.buttons, [{ key: "go", label: "Start", role: "primary" }, { key: "x", label: "X", role: "secondary" }]);
  assert.equal(p!.timeout_s, 30);
  assert.equal(normalizePrompt({ kind: "info" }), null);           // no id
  assert.equal(normalizePrompt({ id: 7, kind: "nonsense" })!.kind, "info");
  const t = normalizePrompt({ id: 8, kind: "text", input: { label: "Name", value: "abcdef", max_len: 3 }, timeout_s: -1 })!;
  assert.deepEqual(t.input, { label: "Name", value: "abc", max_len: 3 });
  assert.equal(t.timeout_s, null);
  assert.deepEqual(normalizePromptClosed({ id: 8, state: "answered" }), { id: 8, state: "answered" });
  assert.equal(normalizePromptClosed({ state: "x" }), null);
});

test("contract: app payload", () => {
  const a = normalizeApp({ phase: "choose_map", title: "MS Farm Bot", version: "1.0.0", lab: true, release: false,
    maps: [{ id: "100040000", name: "FSoE", region: "Victoria", draft: true, picture: "data:image/png;base64,AA", detected: true },
           { id: "100040000", name: "dup" }, { id: "2", name: "remote", picture: "http://example.invalid/x.png" }, { name: "no id" }],
    current_map: { id: "2", name: "remote" } })!;
  assert.equal(a.phase, "choose_map");
  assert.equal(a.maps.length, 2);
  assert.equal(a.maps[0].detected, true); assert.equal(a.maps[0].draft, true);
  assert.equal(a.maps[1].picture, null);                           // only data URIs are shown
  assert.equal(a.current_map, "2");
  assert.equal(normalizeApp({ phase: "main", maps: [], current_map: "100040000" })!.current_map, "100040000");
  assert.equal(normalizeApp({ phase: "other" }), null);
  // release fails closed (F-13 review minor 2): only an explicit false is the development / lab configuration
  assert.equal(a.release, false);
  assert.equal(a.customerPresentation, false);
  assert.equal(normalizeApp({ phase: "main", release: false, customerPresentation: true })!.customerPresentation, true);
  assert.equal(normalizeApp({ phase: "main", release: true, customerPresentation: false })!.customerPresentation, false);
});

test("contract: 0.1.3 catalog chooser rows keep their facts, note and summary", () => {
  const a = normalizeApp({ phase: "choose_map", note: "The map was not recognised automatically (x).", summary: "299 maps ...",
    maps: [{ id: "104040001", name: "Henesys Hunting Ground II", region: "Victoria Road", kind: "catalog",
             facts: [{ key: "geometry", ok: true, text: "Map geometry: yes" },
                     { key: "validated", ok: "yes", text: "Not validated in the lab" },     // ok only when explicitly true
                     { key: "geometry", ok: true, text: "dup" }, { key: "x" }, { text: "no key" }] },
           { id: "unknown_map", name: "My map is not listed", kind: "unknown", note: "Smart Patrol runs only ..." },
           { id: "p", name: "pack", kind: "bogus" }] })!;
  assert.deepEqual(a.maps.map((m) => m.kind), ["catalog", "unknown", "pack"]);   // an unknown kind: a setup card
  assert.deepEqual(a.maps[0].facts, [{ key: "geometry", ok: true, text: "Map geometry: yes" },
                                     { key: "validated", ok: false, text: "Not validated in the lab" }]);
  assert.equal(a.maps[1].note, "Smart Patrol runs only ...");
  assert.equal(a.maps[2].note, null); assert.deepEqual(a.maps[2].facts, []);
  assert.equal(a.note, "The map was not recognised automatically (x).");
  assert.equal(a.summary, "299 maps ...");
  const b = normalizeApp({ phase: "main", maps: [], note: 5, summary: "" })!;
  assert.equal(b.note, null); assert.equal(b.summary, null);
});

test("contract: 0.1.7 the chooser opened without a game picture (no_game) only when explicitly true", () => {
  assert.equal(normalizeApp({ phase: "choose_map", maps: [], no_game: true, note: "No game detected on screen." })!.no_game, true);
  for (const v of [undefined, null, false, 1, "true"])
    assert.equal(normalizeApp({ phase: "choose_map", maps: [], no_game: v })!.no_game, false, String(v));
});

test("contract and toasts: notify", () => {
  assert.deepEqual(normalizeNotify({ level: "bogus", title: "T", text: "x" }), { level: "info", title: "T", text: "x" });
  assert.equal(normalizeNotify({ level: "info" }), null);
  const s = new ToastStore(); let calls = 0; s.subscribe(() => calls++);
  for (let i = 0; i < MAX_TOASTS + 2; i++) s.add({ level: "info", title: `t${i}`, text: "" });
  assert.equal(s.all().length, MAX_TOASTS);
  assert.equal(s.all()[0].title, "t2");
  s.remove(s.all()[0].id);
  assert.equal(s.all().length, MAX_TOASTS - 1);
  assert.equal(calls, MAX_TOASTS + 3);
});
