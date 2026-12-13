/* v0.1.7 phone notifications: the Alerts page's preferences, delivery status and honest trigger list
   (msbot/ui/page_data.py PageData.alerts, msbot/run_notices.py; the model src/screens/alerts-model.ts). "Sent" means
   ntfy.sh accepted the message - the page never says the phone showed it. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  TRIGGERS, deliveryText, deliveryTone, normalizeDelivery, normalizePrefs, prefArg, statusMinutes, triggerState,
} from "../src/screens/alerts-model.ts";

const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, "\"");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const src = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8").replace(/\r\n/g, "\n");

async function render(): Promise<Record<string, string>> {
  const { renderCases } = await import("./design-system/render.mjs");
  return (await renderCases(undefined, "../alerts-notify/cases.tsx")) as Record<string, string>;
}

test("the preferences are read as the app sends them, never guessed", () => {
  const raw = { started: true, finished: false, stops: true, status: true, status_min: 30 };
  assert.deepEqual(normalizePrefs(raw), { started: true, finished: false, stops: true, status: true, statusMin: 30 });
  for (const bad of [null, undefined, {}, [], { ...raw, status_min: 20 }, { ...raw, started: "yes" }, { ...raw, status_min: undefined }])
    assert.equal(normalizePrefs(bad), null, JSON.stringify(bad));
  assert.deepEqual(statusMinutes([15, 30, 60]), [15, 30, 60]); assert.deepEqual(statusMinutes(null), [15, 30, 60]);
  assert.deepEqual(prefArg("statusMin", 60), { status_min: 60 }); assert.deepEqual(prefArg("stops", false), { stops: false });
});

test("the delivery status: sent means accepted by ntfy.sh, a failure names its reason", () => {
  const d = (over: Record<string, unknown>) => normalizeDelivery({ kind: "finished", label: "Session finished", at: "14:03:12", state: "sent", detail: "", ...over })!;
  assert.equal(deliveryText(d({})), "Session finished at 14:03:12: sent (accepted by ntfy.sh)");
  assert.equal(deliveryText(d({ kind: "test", label: "Test" })), "Test at 14:03:12: sent - ntfy.sh accepted it. Check that your phone shows it.");
  assert.equal(deliveryText(d({ state: "failed", detail: "timed out after 8 s (no answer from ntfy.sh)" })),
    "Session finished at 14:03:12: failed - timed out after 8 s (no answer from ntfy.sh)");
  assert.equal(deliveryText(d({ state: "failed", detail: "" })), "Session finished at 14:03:12: failed - unknown reason");
  assert.equal(deliveryText(d({ state: "sending" })), "Session finished at 14:03:12: sending...");
  assert.deepEqual([d({}), d({ state: "failed" }), d({ state: "sending" })].map(deliveryTone), ["ok", "bad", "muted"]);
  for (const bad of [null, {}, { label: "x", at: "1", state: "delivered" }, { label: 1, at: "1", state: "sent" }])
    assert.equal(normalizeDelivery(bad), null);
  assert.doesNotMatch(deliveryText(d({})), /delivered|your phone (got|received|showed)/i);
});

test("the trigger list names every phone notification and its real state", () => {
  assert.deepEqual(TRIGGERS.map((t) => t.key), ["lie_detector", "wrong_map", "key", "stops", "started", "finished", "status"]);
  const prefs = normalizePrefs({ started: true, finished: false, stops: true, status: false, status_min: 15 });
  const state = (k: string, ch = true, p = prefs) => triggerState(TRIGGERS.find((t) => t.key === k)!, ch, p);
  assert.deepEqual(["lie_detector", "wrong_map", "key"].map((k) => state(k)), ["Always", "Always", "Always"]);
  assert.deepEqual(["started", "finished", "stops", "status"].map((k) => state(k)), ["On", "Off", "On", "Off"]);
  assert.equal(state("lie_detector", false), "No channel"); assert.equal(state("started", false), "No channel");
  assert.equal(state("started", true, null), "Not available");
});

test("the page: the preferences card right below Phone alerts, the delivery line, the honest list", async () => {
  const r = await render();
  const h = r["defaults, nothing sent yet"], t = text(h);
  const phone = t.indexOf("Phone alerts"), notif = t.indexOf("Notifications"), list = t.indexOf("You are alerted when");
  assert.ok(phone >= 0 && notif > phone && list > notif, t);
  for (const name of ["started", "finished", "stops", "status"]) assert.match(h, new RegExp(`data-pref="${name}"`));
  assert.equal((h.match(/role="switch"/g) ?? []).length, 4);
  assert.match(t, /Session started On .*Session finished On .*Unexpected stops On .*Status updates Off/);
  assert.match(h, /aria-label="Status update interval"/);
  assert.doesNotMatch(t, /Last notification/);                               // nothing sent yet: no line
  for (const k of ["lie_detector", "wrong_map", "key", "stops", "started", "finished", "status"]) assert.match(h, new RegExp(`data-trigger="${k}"`));
  assert.match(t, /Lie Detector on screen Always/); assert.match(t, /Session finished On/); assert.match(t, /Status updates Off/);
  assert.match(t, /"Sent" means ntfy\.sh accepted it; check that your phone shows it\./);
  assert.match(text(r["sent"]), /Last notification: Session finished at 14:03:12: sent \(accepted by ntfy\.sh\)/);
  assert.match(r["sent"], /text-success" data-delivery="sent"/);
  assert.match(text(r["test sent"]), /Last notification: Test at 14:03:12: sent - ntfy\.sh accepted it\. Check that your phone shows it\./);
  assert.match(text(r["failed 429"]), /Last notification: Status update at 15:00:01: failed - ntfy\.sh answered HTTP 429 \(too many messages - try again later\)/);
  assert.match(r["failed 429"], /text-danger" data-delivery="failed"/);
  assert.match(text(r["sending"]), /Session started at 13:00:00: sending\.\.\./);
  const s = text(r["status on every 30 min, started off"]);
  assert.match(s, /Session started Off/); assert.match(s, /Status updates On/);
  assert.match(r["status on every 30 min, started off"], /30 minutes/);
  for (const [k, h2] of Object.entries(r)) assert.doesNotMatch(text(h2), /delivered to your phone|your phone (got|received) it/i, k);
});

test("without a channel nothing is sent, and the page says so", async () => {
  const t = text((await render())["no channel"]);
  assert.match(t, /Off - only the PC beeps/);
  assert.match(t, /Set a phone channel first - nothing is sent without one\. Your choices are kept\./);
  assert.match(t, /Lie Detector on screen No channel/); assert.match(t, /Session started No channel/);
  assert.match(t, /Last notification: Session started at 13:00:00: failed - channel not set/);
});

test("an older app (no preferences): no preference controls, its test line, only the always-on triggers", async () => {
  const h = (await render())["an older app (no preferences, its test line)"], t = text(h);
  assert.doesNotMatch(t, /Notifications What your phone gets/); assert.doesNotMatch(h, /role="switch"/);
  assert.match(t, /Last test \(12:00:00\): failed \(URLError: x\)/);
  assert.deepEqual([...h.matchAll(/data-trigger="([^"]+)"/g)].map((m) => m[1]), ["lie_detector", "wrong_map", "key"]);
});

test("the page sends the preferences with alerts.prefs only and reuses the existing components", () => {
  const s = src("../src/screens/alerts.tsx");
  assert.match(s, /send\("alerts\.prefs", prefArg\(name, v\)\)/);
  assert.doesNotMatch(s, /send\("alerts\.(?!prefs|set_channel)/);           // the rest stay ActionButtons as before
  assert.match(s, /import \{ Switch \} from "@\/components\/ui\/switch"/);
  assert.match(s, /import \{ Choice \} from "@\/screens\/calibration\/shared"/);
  assert.doesNotMatch(s, /style=\{\{/);                                     // no inline styles: the shared classes only
});
