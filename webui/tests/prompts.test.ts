/* Prompt queue and first-focus rules. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { MAX_QUEUE, PromptQueue, escapeKey, initialFocusKey } from "../src/bridge/prompts.ts";
import type { Prompt, PromptButton } from "../src/bridge/types.ts";

const P = (id: string | number, kind: Prompt["kind"], buttons: PromptButton[], default_key: string | null = null): Prompt =>
  ({ id, kind, title: "t", text: "x", buttons, default_key, input: null, timeout_s: null });
const B = (key: string, role: PromptButton["role"]): PromptButton => ({ key, label: key, role });

test("queue: one at a time in arrival order; prompt_closed removes it wherever it is", () => {
  const q = new PromptQueue(); let n = 0; q.subscribe(() => n++);
  q.add(P(1, "info", [])); q.add(P(2, "info", [])); q.add(P(3, "info", []));
  assert.equal(q.current()!.prompt.id, 1);
  assert.equal(q.close(2), true);                                   // queued one closed by the app
  assert.deepEqual(q.all().map((e) => e.prompt.id), [1, 3]);
  assert.equal(q.close(1), true);
  assert.equal(q.current()!.prompt.id, 3);
  assert.equal(q.close(99), false);
  assert.ok(n >= 5);
});

test("queue: the same id updates in place; a full queue drops new prompts (never answers them)", () => {
  const q = new PromptQueue();
  q.add(P("a", "info", [])); q.add(P("b", "info", []));
  q.add({ ...P("a", "warning", []), text: "new" });
  assert.deepEqual(q.all().map((e) => [e.prompt.id, e.prompt.kind]), [["a", "warning"], ["b", "info"]]);
  for (let i = 0; i < MAX_QUEUE; i++) q.add(P(`x${i}`, "info", []));
  assert.equal(q.all().length, MAX_QUEUE);
  assert.equal(q.add(P("late", "info", [])), false);
});

test("queue: page-local prompts are never closed by the app's prompt_closed", () => {
  const q = new PromptQueue(); let answered: string | null | undefined;
  q.add(P("page-1", "confirm", [B("cancel", "cancel"), B("ok", "destructive")]), (k) => { answered = k; });
  assert.equal(q.close("page-1"), false);
  assert.equal(q.all().length, 1);
  assert.equal(q.close("page-1", true), true);
  assert.equal(answered, undefined);                                // closing is not answering
});

test("queue: busy / refused state of an app prompt", () => {
  const q = new PromptQueue();
  q.add(P(5, "confirm", [B("no", "cancel"), B("yes_key", "primary")]));
  q.mark(5, true, null); assert.equal(q.current()!.busy, true);
  q.mark(5, false, "expired"); assert.equal(q.current()!.busy, false); assert.equal(q.current()!.error, "expired");
});

test("first focus: a confirm never starts on the starting or destructive button", () => {
  const start = P(1, "confirm", [B("start", "primary"), B("cancel", "cancel")], "start");
  assert.equal(initialFocusKey(start), "cancel");
  const del = P(2, "choice", [B("del", "destructive"), B("keep", "secondary")], "del");
  assert.equal(initialFocusKey(del), "keep");
  const onlyStart = P(3, "confirm", [B("start", "primary")], "start");
  assert.equal(initialFocusKey(onlyStart), null);                  // nothing focused: Enter does nothing
  const onlyDestroy = P(4, "warning", [B("del", "destructive")]);
  assert.equal(initialFocusKey(onlyDestroy), null);
});

test("first focus: default key otherwise; an info OK button may be focused", () => {
  assert.equal(initialFocusKey(P(1, "info", [B("ok", "primary")], "ok")), "ok");
  assert.equal(initialFocusKey(P(2, "info", [B("ok", "primary")])), "ok");
  assert.equal(initialFocusKey(P(3, "choice", [B("a", "secondary"), B("b", "secondary")], "b")), "b");
  assert.equal(initialFocusKey(P(4, "choice", [B("a", "primary"), B("b", "cancel")])), "b");
});

test("escape: the cancel button's key, else null", () => {
  assert.equal(escapeKey(P(1, "confirm", [B("go", "primary"), B("stop", "cancel")])), "stop");
  assert.equal(escapeKey(P(2, "info", [B("ok", "primary")])), null);
  assert.equal(escapeKey(P(3, "info", [])), null);
});
