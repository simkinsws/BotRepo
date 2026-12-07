/* The update notice: payload checks, what each state shows, the confirmation text, when the page asks and checks,
   the close countdown. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { ASK_START, ASK_STATE_MS, ASK_TRIES, AUTO_RETRY_MS, AUTO_START, AUTO_TRIES, CLOSE_AFTER_S, UPDATE_STATES, closeIn,
  closing, confirmDialog, normalizeUpdate, notice, percent, restarts, shouldAutoCheck, unavailable, wantsState,
  type UpdateInfo } from "../src/screens/update/model.ts";

const base: UpdateInfo = { state: "idle", current_version: "1.0.0", available_version: null, notes: null, progress: null,
                           error: null };
const at = (o: Partial<UpdateInfo>): UpdateInfo => ({ ...base, ...o });
const offer = at({ state: "available", available_version: "1.0.1", notes: "What's new:\n- faster" });

test("normalizeUpdate: every state of the contract, exactly the fields Python sends", () => {
  for (const state of UPDATE_STATES) assert.equal(normalizeUpdate({ ...base, state })?.state, state);
  assert.deepEqual(normalizeUpdate(offer), offer);
  const e = normalizeUpdate({ ...base, state: "failed", error: { code: "signature", message: "refused" } });
  assert.deepEqual(e?.error, { code: "signature", message: "refused" });
  assert.equal(normalizeUpdate({ ...base, state: "downloading", progress: 1.7 })?.progress, 1);   // clamped
  assert.equal(normalizeUpdate({ ...base, state: "downloading", progress: -1 })?.progress, 0);
});

test("normalizeUpdate: anything else is not a payload (the page ignores it)", () => {
  const bad: unknown[] = [undefined, null, "x", 5, [], {}, { ...base, state: "installed" }, { ...base, state: "IDLE" },
    { ...base, current_version: 1 }, { ...base, current_version: "" }, { ...base, available_version: "1.0" },
    { ...base, available_version: "01.0.1" }, { ...base, available_version: 101 }, { ...base, notes: 5 },
    { ...base, notes: "x".repeat(20001) }, { ...base, progress: "50" }, { ...base, progress: NaN },
    { ...base, progress: Infinity }, { ...base, error: "failed" }, { ...base, error: { code: 1, message: "m" } },
    { ...base, error: { code: "x" } }, { ...base, error: [] }];
  for (const b of bad) assert.equal(normalizeUpdate(b), null, JSON.stringify(b));
});

test("notice: quiet states show nothing; not available in this build shows nothing", () => {
  for (const state of ["idle", "checking", "up_to_date"] as const) assert.equal(notice(at({ state })), null);
  const na = at({ error: { code: "unavailable", message: "Updates are not available in this build (x)." } });
  assert.equal(notice(na), null);
  assert.equal(unavailable(na), true);
  assert.equal(unavailable(base), false);
  assert.equal(notice(null), null);
});

test("notice: available offers Install... and Later; the steps are busy without actions", () => {
  const n = notice(offer)!;
  assert.match(n.title, /1\.0\.1/); assert.match(n.text, /1\.0\.0/);
  assert.deepEqual(n.actions, ["install", "later"]);
  const d = notice(at({ state: "downloading", available_version: "1.0.1", progress: 0.42 }))!;
  assert.equal(d.busy, true); assert.equal(d.progress, 0.42); assert.deepEqual(d.actions, []); assert.match(d.text, /42 %/);
  for (const state of ["verifying", "installing"] as const) {
    const s = notice(at({ state, available_version: "1.0.1" }))!;
    assert.equal(s.busy, true); assert.deepEqual(s.actions, []); assert.equal(s.progress, null);
  }
});

test("notice: the outcome - installed and closing, failed (retry), rolled back and manual (dismiss only)", () => {
  const ready = at({ state: "ready", available_version: "1.0.1" });
  const r = notice(ready)!;
  assert.equal(r.tone, "ok"); assert.deepEqual(r.actions, ["close_now"]); assert.match(r.text, /restarts now/);
  assert.match(r.text, /previous version comes back/); assert.equal(restarts(ready), true);
  const noRestart = at({ state: "ready", available_version: "1.0.1", error: { code: "relaunch",
    message: "Version 1.0.1 is installed, but MS Farm Bot could not restart by itself. Start it again from the Start menu." } });
  const nr = notice(noRestart)!;
  assert.equal(nr.tone, "ok"); assert.deepEqual(nr.actions, ["close_now"]); assert.match(nr.text, /Start it again/);
  assert.doesNotMatch(nr.text, /restarts now/); assert.equal(restarts(noRestart), false);
  assert.equal(restarts(offer), false); assert.equal(restarts(null), false);
  const f = notice(at({ state: "failed", error: { code: "package", message: "The update package was refused." } }))!;
  assert.equal(f.tone, "bad"); assert.equal(f.text, "The update package was refused."); assert.deepEqual(f.actions, ["retry", "dismiss"]);
  const rb = notice(at({ state: "failed", error: { code: "rolled_back", message: "Version 1.0.1 could not start." } }))!;
  assert.equal(rb.title, "Update undone"); assert.equal(rb.tone, "warn"); assert.deepEqual(rb.actions, ["dismiss"]);
  const m = notice(at({ state: "failed", available_version: "2.0.0", error: { code: "manual_required", message: "m" } }))!;
  assert.deepEqual(m.actions, ["dismiss"]);
  const fa = notice(at({ state: "failed", error: { code: "farming", message: "Stop farming." } }))!;
  assert.equal(fa.title, "Update not installed"); assert.deepEqual(fa.actions, ["retry", "dismiss"]);
  const unknown = notice(at({ state: "failed", error: { code: "something_new", message: "shown as sent" } }))!;
  assert.equal(unknown.title, "Update failed"); assert.equal(unknown.text, "shown as sent");
  assert.equal(closing(at({ state: "ready" })), true); assert.equal(closing(at({ state: "installing" })), true);
  assert.equal(closing(offer), false); assert.equal(closing(null), false);
});

test("confirmDialog: only for an offer; the version and the notes as plain text", () => {
  const d = confirmDialog(offer)!;
  assert.equal(d.title, "Install version 1.0.1?");
  assert.equal(d.confirm, "Install 1.0.1");
  assert.match(d.text, /You have version 1\.0\.0\./);
  assert.match(d.text, /What's new in 1\.0\.1:\nWhat's new:\n- faster/);
  assert.match(d.text, /signature/); assert.match(d.text, /settings, profiles and calibration are kept/);
  assert.match(d.text, /restarts by itself/);
  assert.match(confirmDialog({ ...offer, notes: "  " })!.text, /No release notes\./);
  assert.match(confirmDialog({ ...offer, notes: "<b>x</b>" })!.text, /<b>x<\/b>/);       // text, never HTML
  for (const u of [null, base, at({ state: "available" }), at({ state: "downloading", available_version: "1.0.1" })])
    assert.equal(confirmDialog(u), null);
});

test("wantsState: once a map is open, not during a question, bounded", () => {
  assert.equal(wantsState(null, "main", false, ASK_START, 1000), true);
  assert.equal(wantsState(null, "choose_map", false, ASK_START, 1000), false);
  assert.equal(wantsState(null, undefined, false, ASK_START, 1000), false);
  assert.equal(wantsState(null, "main", true, ASK_START, 1000), false);
  assert.equal(wantsState(base, "main", false, ASK_START, 1000), false);
  assert.equal(wantsState(null, "main", false, { tries: 1, last: 1000 }, 1000 + ASK_STATE_MS - 1), false);
  assert.equal(wantsState(null, "main", false, { tries: 1, last: 1000 }, 1000 + ASK_STATE_MS), true);
  assert.equal(wantsState(null, "main", false, { tries: ASK_TRIES, last: 0 }, 1e9), false);
});

test("shouldAutoCheck: once per page session, only from a quiet idle with updates available", () => {
  assert.equal(shouldAutoCheck(base, "main", false, AUTO_START, 5), true);
  assert.equal(shouldAutoCheck(base, "choose_map", false, AUTO_START, 5), false);
  assert.equal(shouldAutoCheck(base, "main", true, AUTO_START, 5), false);                 // a question is open
  assert.equal(shouldAutoCheck(null, "main", false, AUTO_START, 5), false);
  assert.equal(shouldAutoCheck(at({ error: { code: "unavailable", message: "m" } }), "main", false, AUTO_START, 5), false);
  assert.equal(shouldAutoCheck(at({ state: "failed", error: { code: "rolled_back", message: "m" } }), "main", false, AUTO_START, 5), false);
  assert.equal(shouldAutoCheck(offer, "main", false, AUTO_START, 5), false);
  assert.equal(shouldAutoCheck(base, "main", false, { ...AUTO_START, done: true }, 5), false);
  assert.equal(shouldAutoCheck(base, "main", false, { tries: 1, last: 0, done: false }, AUTO_RETRY_MS - 1), false);
  assert.equal(shouldAutoCheck(base, "main", false, { tries: 1, last: 0, done: false }, AUTO_RETRY_MS), true);
  assert.equal(shouldAutoCheck(base, "main", false, { tries: AUTO_TRIES, last: 0, done: false }, 1e9), false);
});

test("closeIn and percent", () => {
  assert.equal(closeIn(1000, 1000), CLOSE_AFTER_S);
  assert.equal(closeIn(1000, 1999), CLOSE_AFTER_S);
  assert.equal(closeIn(1000, 2000), CLOSE_AFTER_S - 1);
  assert.equal(closeIn(1000, 1000 + CLOSE_AFTER_S * 1000), 0);
  assert.equal(closeIn(1000, 1e9), 0);
  assert.equal(closeIn(1000, 0), CLOSE_AFTER_S);                                     // a clock set back: never early
  assert.equal(percent(null), ""); assert.equal(percent(0), "0 %"); assert.equal(percent(0.426), "43 %");
  assert.equal(percent(1), "100 %"); assert.equal(percent(2), "100 %");
});
