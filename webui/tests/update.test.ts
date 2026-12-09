/* The update notice: payload checks (the signed size included), what each state shows (the install steps, the
   failure texts), the confirmation text, when the page asks and checks, the close countdown. Run: npm test.
   Source files are read with CRLF turned into LF: a Windows checkout with core.autocrlf has CRLF line ends, the same
   blob as an LF checkout, and the multi-line source checks are written with \n. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ASK_START, ASK_STATE_MS, ASK_TRIES, AUTO_RETRY_MS, AUTO_START, AUTO_TRIES, AUTO_WAITS, AUTO_WAIT_MS,
  CLOSE_AFTER_S, FAILURES, MAX_NOTES_CHARS, MAX_PACKAGE_BYTES, READINESS_RUNNING, READY_RETRY_MS, READY_START,
  READY_TRIES, STAGES, UPDATE_STATES, afterAutoCheck, closeIn, closing,
  confirmDialog, formatSize, installSteps, normalizeUpdate, notesFit, notice, percent, restarts, screenHasData, shouldAutoCheck,
  stageOf, stepState, unavailable, wantsReady, wantsState, type AutoCheck, type UpdateInfo } from "../src/screens/update/model.ts";

const base: UpdateInfo = { state: "idle", current_version: "1.0.0", available_version: null, notes: null, size: null,
                           progress: null, updated_from: null, error: null };
const at = (o: Partial<UpdateInfo>): UpdateInfo => ({ ...base, ...o });
const offer = at({ state: "available", available_version: "1.0.1", notes: "What's new:\n- faster", size: 231412345 });

test("normalizeUpdate: every state of the contract, exactly the fields Python sends", () => {
  for (const state of UPDATE_STATES.filter((x) => x !== "updated")) assert.equal(normalizeUpdate({ ...base, state })?.state, state);
  assert.deepEqual(normalizeUpdate({ ...base, state: "updated", current_version: "1.0.1", updated_from: "1.0.0" }),
                   { ...base, state: "updated", current_version: "1.0.1", updated_from: "1.0.0" });
  // updated_from: a version exactly with "updated"; absent counts as null (nothing else is accepted)
  for (const bad of [{ ...base, state: "updated" }, { ...base, state: "updated", updated_from: "1.0" },
    { ...base, state: "updated", updated_from: 1 }, { ...base, updated_from: "1.0.0" }, { ...base, updated_from: "x" }]) {
    assert.equal(normalizeUpdate(bad), null, JSON.stringify(bad));
  }
  const { updated_from: _u, ...old } = base;
  assert.deepEqual(normalizeUpdate(old), base);
  assert.deepEqual(normalizeUpdate(offer), offer);
  const e = normalizeUpdate({ ...base, state: "failed", error: { code: "signature", message: "refused" } });
  assert.deepEqual(e?.error, { code: "signature", message: "refused" });
  assert.equal(normalizeUpdate({ ...base, state: "downloading", progress: 1.7 })?.progress, 1);   // clamped
  assert.equal(normalizeUpdate({ ...base, state: "downloading", progress: -1 })?.progress, 0);
  for (const size of [1, 231412345, MAX_PACKAGE_BYTES]) assert.equal(normalizeUpdate({ ...offer, size })?.size, size);
});

/** A constant of msbot/update/manifest.py, read from the source (a whole number or a product / power of numbers). */
function pyConstant(name: string): number {
  const py = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../msbot/update/manifest.py"), "utf8").replace(/\r\n/g, "\n");
  const m = new RegExp(`^${name} = ([0-9_ *]+?)\\s*(?:#.*)?$`, "m").exec(py);
  assert.ok(m, `${name} in manifest.py`);
  const terms = m[1].replace(/_/g, "").trim();
  const pow = /^(\d+) \* (\d+) \*\* (\d+)$/.exec(terms);
  if (pow) return Number(pow[1]) * Number(pow[2]) ** Number(pow[3]);
  assert.match(terms, /^\d+$/, `${name}: a form this test reads`);
  return Number(terms);
}

test("the page's limits are the manifest's own (msbot/update/manifest.py)", () => {
  assert.equal(MAX_PACKAGE_BYTES, pyConstant("MAX_PACKAGE_BYTES"));
  assert.equal(MAX_NOTES_CHARS, pyConstant("MAX_NOTES_CHARS"));
});

test("the notes limit counts characters as Python does (code points), at the boundary", () => {
  const emoji = "\u{1F600}";                                             // 1 code point, 2 UTF-16 units
  assert.equal(emoji.length, 2);
  const full = emoji.repeat(MAX_NOTES_CHARS);                            // 20,000 characters, 40,000 units
  assert.deepEqual(normalizeUpdate({ ...offer, notes: full })?.notes, full);
  assert.equal(normalizeUpdate({ ...offer, notes: full + emoji }), null);
  assert.equal(normalizeUpdate({ ...offer, notes: full + "x" }), null);
  const mixed = "x".repeat(MAX_NOTES_CHARS - 1) + emoji;                 // 20,000 characters, 20,001 units
  assert.equal(normalizeUpdate({ ...offer, notes: mixed })?.notes, mixed);
  assert.equal(normalizeUpdate({ ...offer, notes: "x".repeat(MAX_NOTES_CHARS) })?.notes?.length, MAX_NOTES_CHARS);
  assert.equal(normalizeUpdate({ ...offer, notes: "x".repeat(MAX_NOTES_CHARS + 1) }), null);
  const lone = "\uD83D".repeat(MAX_NOTES_CHARS);                         // lone surrogates: 1 each, as in Python
  assert.equal(notesFit(lone), true); assert.equal(notesFit(lone + "\uD83D"), false);
  assert.equal(notesFit(5), false);
});

test("normalizeUpdate: U-1 an invalid size refuses the whole payload; a size needs an offered version", () => {
  const bad: unknown[] = [0, -1, 1.5, "231412345", NaN, Infinity, MAX_PACKAGE_BYTES + 1, true, {}];
  for (const size of bad) assert.equal(normalizeUpdate({ ...offer, size }), null, String(size));
  assert.equal(normalizeUpdate({ ...base, size: 10 }), null);           // a size without an offered version
  const { size: _omit, ...noKey } = offer;
  assert.equal(normalizeUpdate(noKey), null);                           // the key is part of the contract
  assert.equal(normalizeUpdate({ ...offer, size: null })?.size, null);
});

test("formatSize: MB = 1,000,000 bytes, one decimal, plus the exact signed byte count", () => {
  assert.equal(formatSize(231412345), "231.4 MB (231,412,345 bytes)");
  assert.equal(formatSize(160416948), "160.4 MB (160,416,948 bytes)");
  assert.equal(formatSize(1000000), "1.0 MB (1,000,000 bytes)");
  assert.equal(formatSize(MAX_PACKAGE_BYTES), "2147.5 MB (2,147,483,648 bytes)");
  assert.equal(formatSize(1), "less than 0.1 MB (1 byte)");
  assert.equal(formatSize(49999), "less than 0.1 MB (49,999 bytes)");
  assert.equal(formatSize(50000), "0.1 MB (50,000 bytes)");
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
  // a check the user asked for (Try again): its progress and its "up to date" are shown
  const c = notice(at({ state: "checking" }), true)!;
  assert.equal(c.busy, true); assert.deepEqual(c.actions, []); assert.equal(c.steps, null); assert.equal(c.progress, null);
  const ok = notice(at({ state: "up_to_date" }), true)!;
  assert.equal(ok.tone, "ok"); assert.match(ok.title, /up to date/); assert.match(ok.text, /latest version, 1\.0\.0/);
  assert.deepEqual(ok.actions, ["dismiss"]);
  assert.equal(notice(at({ state: "idle" }), true), null);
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
  assert.equal(n.size, "231.4 MB (231,412,345 bytes)"); assert.equal(n.stage, null);
  assert.equal(notice({ ...offer, size: null })!.size, "not reported");
  const d = notice(at({ state: "downloading", available_version: "1.0.1", size: 231412345, progress: 0.42 }))!;
  assert.equal(d.busy, true); assert.equal(d.progress, 0.42); assert.deepEqual(d.actions, []);
  assert.equal(d.text, "Downloaded 42 % of 231.4 MB."); assert.equal(d.stage, "download");
  for (const state of ["verifying", "installing"] as const) {
    const s = notice(at({ state, available_version: "1.0.1", size: 231412345 }))!;
    assert.equal(s.busy, true); assert.deepEqual(s.actions, []); assert.equal(s.progress, null);       // no invented %
    assert.doesNotMatch(s.text, /%/);
  }
});

test("the install steps: only the ones the updater reports, in order; installed only at ready", () => {
  assert.deepEqual([...STAGES], ["download", "verify", "install", "restart"]);
  const of = (state: UpdateInfo["state"]) => stageOf(at({ state, available_version: "1.0.1" }));
  assert.deepEqual(["downloading", "verifying", "installing", "ready"].map((s) => of(s as UpdateInfo["state"])),
                   ["download", "verify", "install", "restart"]);
  for (const s of ["idle", "checking", "available", "failed", "up_to_date", "updated"] as const) assert.equal(of(s), null);
  assert.equal(stageOf(null), null);
  assert.deepEqual(STAGES.map((s) => stepState(s, "install")), ["done", "done", "current", "todo"]);
  assert.deepEqual(STAGES.map((s) => stepState(s, "download")), ["current", "todo", "todo", "todo"]);
  assert.match(notice(at({ state: "installing", available_version: "1.0.1" }))!.title, /^Installing/);
  assert.match(notice(at({ state: "ready", available_version: "1.0.1" }))!.title, /installed$/);
  const steps = (o: Partial<UpdateInfo>) => installSteps(at({ available_version: "1.0.1", ...o }))?.map((s) => `${s.label}:${s.state}`);
  assert.deepEqual(steps({ state: "installing" }), ["Download:done", "Check:done", "Install:current", "Restart:todo"]);
  assert.deepEqual(steps({ state: "ready" }), ["Download:done", "Check:done", "Install:done", "Restart:current"]);
  // installed, but the app could not start its own restart: no restart is under way; the user starts it again
  assert.deepEqual(steps({ state: "ready", error: { code: "relaunch", message: "Start it again." } }),
                   ["Download:done", "Check:done", "Install:done", "Start again:todo"]);
  assert.equal(installSteps(offer), null); assert.equal(installSteps(null), null);
  assert.deepEqual(notice(at({ state: "verifying", available_version: "1.0.1" }))!.steps?.map((s) => s.state),
                   ["done", "current", "todo", "todo"]);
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
  assert.equal(f.tone, "bad"); assert.equal(f.text, FAILURES.package.text); assert.deepEqual(f.actions, ["retry", "dismiss"]);
  assert.equal(f.details, "The update package was refused."); assert.equal(f.next, FAILURES.package.next);
  const rb = notice(at({ state: "failed", error: { code: "rolled_back", message: "Version 1.0.1 did not finish starting." } }))!;
  assert.equal(rb.title, "Previous version restored"); assert.equal(rb.tone, "warn"); assert.deepEqual(rb.actions, ["dismiss"]);
  assert.equal(rb.text, "Version 1.0.1 did not finish starting."); assert.equal(rb.details, null); // the app's own text
  assert.match(rb.next!, /not offered again; a newer version will be/);
  // success: the new version reported its readiness (Python's "updated"): every step done, one Dismiss
  const up = notice(at({ state: "updated", current_version: "1.0.1", updated_from: "1.0.0" }))!;
  assert.equal(up.tone, "ok"); assert.equal(up.title, "Updated to version 1.0.1");
  assert.match(up.text, /from version 1\.0\.0 and has started correctly/);
  assert.match(up.text, /settings, profiles and calibration are kept/);
  assert.deepEqual(up.actions, ["dismiss"]); assert.equal(up.busy, false); assert.equal(up.progress, null);
  assert.deepEqual(up.steps?.map((s) => `${s.label}:${s.state}`), ["Download:done", "Check:done", "Install:done", "Restart:done"]);
  assert.equal(closing(at({ state: "updated", updated_from: "0.9.0" })), false);
  const m = notice(at({ state: "failed", available_version: "2.0.0", error: { code: "manual_required", message: "m" } }))!;
  assert.deepEqual(m.actions, ["dismiss"]);
  const fa = notice(at({ state: "failed", error: { code: "farming", message: "Stop farming." } }))!;
  assert.equal(fa.title, "Update not installed"); assert.deepEqual(fa.actions, ["retry", "dismiss"]);
  const unknown = notice(at({ state: "failed", error: { code: "something_new", message: "shown as sent" } }))!;
  assert.equal(unknown.title, "Update failed"); assert.equal(unknown.text, "shown as sent");
  assert.equal(unknown.next, null); assert.deepEqual(unknown.actions, ["retry", "dismiss"]);
  for (const code of ["constructor", "__proto__", "toString", "hasOwnProperty"]) {       // never an inherited property
    const x = notice(at({ state: "failed", error: { code, message: "m" } }))!;
    assert.equal(x.title, "Update failed", code); assert.equal(x.text, "m", code);
  }
  assert.equal(closing(at({ state: "ready" })), true); assert.equal(closing(at({ state: "installing" })), true);
  assert.equal(closing(offer), false); assert.equal(closing(null), false);
});

test("confirmDialog: only for an offer; the version, the signed size and the notes as plain text", () => {
  const d = confirmDialog(offer)!;
  assert.equal(d.title, "Install version 1.0.1?");
  assert.equal(d.confirm, "Install 1.0.1");
  assert.match(d.text, /You have version 1\.0\.0\.\nDownload size: 231\.4 MB \(231,412,345 bytes\)\n/);
  assert.match(confirmDialog({ ...offer, size: null })!.text, /Download size: not reported/);
  assert.match(d.text, /What's new in 1\.0\.1:\nWhat's new:\n- faster/);
  assert.match(d.text, /signature/); assert.match(d.text, /settings, profiles and calibration are kept/);
  assert.match(d.text, /restarts by itself/);
  assert.match(d.text, /previous version is kept until the new one has started correctly/);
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

test("shouldAutoCheck: once per page session, only from a quiet idle with updates available, after readiness", () => {
  assert.equal(shouldAutoCheck(base, "main", false, AUTO_START, 5, false), false);      // readiness not settled (M-1)
  assert.equal(shouldAutoCheck(base, "main", false, AUTO_START, 5, true), true);
  assert.equal(shouldAutoCheck(base, "choose_map", false, AUTO_START, 5, true), false);
  assert.equal(shouldAutoCheck(base, "main", true, AUTO_START, 5, true), false);                 // a question is open
  assert.equal(shouldAutoCheck(null, "main", false, AUTO_START, 5, true), false);
  assert.equal(shouldAutoCheck(at({ error: { code: "unavailable", message: "m" } }), "main", false, AUTO_START, 5, true), false);
  assert.equal(shouldAutoCheck(at({ state: "failed", error: { code: "rolled_back", message: "m" } }), "main", false, AUTO_START, 5, true), false);
  assert.equal(shouldAutoCheck(offer, "main", false, AUTO_START, 5, true), false);
  assert.equal(shouldAutoCheck(base, "main", false, { ...AUTO_START, done: true }, 5, true), false);
  assert.equal(shouldAutoCheck(base, "main", false, { tries: 1, last: 0, done: false }, AUTO_RETRY_MS - 1, true), false);
  assert.equal(shouldAutoCheck(base, "main", false, { tries: 1, last: 0, done: false }, AUTO_RETRY_MS, true), true);
  assert.equal(shouldAutoCheck(base, "main", false, { tries: AUTO_TRIES, last: 0, done: false }, 1e9, true), false);
});

test("afterAutoCheck: Python still recording the start is retried soon, counts no try, bounded (round 2 MINOR-1)", () => {
  // Python's own refusal text, read from update_commands.py: the page recognises exactly it
  const py = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../msbot/ui/update_commands.py"), "utf8").replace(/\r\n/g, "\n");
  assert.ok(py.includes(`READINESS_RUNNING = "${READINESS_RUNNING}"`), "the same text in Python");
  assert.ok(AUTO_WAITS * AUTO_WAIT_MS >= 120000 && AUTO_WAIT_MS < AUTO_RETRY_MS);
  // the order on the page: readiness accepted (readied), the first check sent (a try counted), refused while running
  let a: AutoCheck = { ...AUTO_START, tries: 1, last: 1000 };
  a = afterAutoCheck(a, false, READINESS_RUNNING, 1100);
  assert.deepEqual([a.tries, a.wait, a.waits, a.last, a.done], [0, true, 1, 1100, false]);   // the try is given back
  assert.equal(shouldAutoCheck(base, "main", false, a, 1100 + AUTO_WAIT_MS - 1, true), false);
  assert.equal(shouldAutoCheck(base, "main", false, a, 1100 + AUTO_WAIT_MS, true), true);    // 3 s, not 30 s
  // M-1 kept: while "updated" shows nothing is sent; after Dismiss (idle) the waiting check goes at once
  assert.equal(shouldAutoCheck(at({ state: "updated", current_version: "1.0.1", updated_from: "1.0.0" }), "main", false, a, 1e9, true), false);
  assert.equal(shouldAutoCheck(base, "main", false, a, 1e9, true), true);
  // accepted: done, never again
  const ok = afterAutoCheck({ ...a, tries: 1 }, true, "checking for updates", 5000);
  assert.equal(ok.done, true); assert.equal(shouldAutoCheck(base, "main", false, ok, 1e9, true), false);
  // any other refusal is an ordinary one: the try stays counted, AUTO_RETRY_MS
  const other = afterAutoCheck({ ...a, tries: 1, last: 7000 }, false, "a question is open - answer it first", 7100);
  assert.deepEqual([other.tries, other.wait, other.last], [1, false, 7000]);
  assert.equal(shouldAutoCheck(base, "main", false, other, 7000 + AUTO_RETRY_MS - 1, true), false);
  // bounded: after AUTO_WAITS such refusals it counts like an ordinary one, so AUTO_TRIES still ends it
  let b: AutoCheck = { ...AUTO_START };
  for (let k = 0; k < AUTO_WAITS; k++) {
    b = afterAutoCheck({ ...b, tries: b.tries + 1 }, false, READINESS_RUNNING, k);
    assert.equal(b.tries, 0);
  }
  b = afterAutoCheck({ ...b, tries: b.tries + 1 }, false, READINESS_RUNNING, 1e6);
  assert.deepEqual([b.tries, b.wait, b.waits], [1, false, AUTO_WAITS]);
});

test("screenHasData: the current phase's screen has its data, as App.tsx chooses the screen (review M-2)", () => {
  assert.equal(screenHasData(undefined, false, false), false);                              // no app state yet
  assert.equal(screenHasData("account", true, false), true);                                // the account screens
  assert.equal(screenHasData("choose_map", true, false), true);                             // the map chooser
  assert.equal(screenHasData("main", true, false), false);                                  // "Waiting": no snapshot yet
  assert.equal(screenHasData("main", true, true), true);                                    // the main screen with its data
  assert.equal(screenHasData("main", false, true), false);
});

test("wantsReady: once the screen has its data, in any phase, not during a question, retried, bounded", () => {
  assert.equal(wantsReady(true, false, READY_START, 5), true);
  assert.equal(wantsReady(false, false, READY_START, 5), false);                         // the screen has no data yet
  assert.equal(wantsReady(true, true, READY_START, 5), false);                           // a question is open
  assert.equal(wantsReady(true, false, { ...READY_START, done: true }, 5), false);       // accepted: once per session
  assert.equal(wantsReady(true, false, { tries: 1, last: 1000, done: false }, 1000 + READY_RETRY_MS - 1), false);
  assert.equal(wantsReady(true, false, { tries: 1, last: 1000, done: false }, 1000 + READY_RETRY_MS), true);
  assert.equal(wantsReady(true, false, { tries: READY_TRIES, last: 0, done: false }, 1e9), false);
  assert.ok(READY_TRIES * READY_RETRY_MS >= 30000, "a refusal for half a minute does not lose readiness");
});

test("the readiness signal: sent from the root plugin, outside the card's boundary, any phase (update.ready)", () => {
  const src = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/screens/update/index.tsx"), "utf8").replace(/\r\n/g, "\n");
  assert.match(src, /send\("update\.ready"\)/);
  assert.match(src, /<Boundary onError=\{settled\}><ReadySignal onSettled=\{settled\} \/><\/Boundary><Boundary><UpdateCard readied=\{readied\} \/><\/Boundary>/);
  // round 2 NIT-1: a fault in the readiness signal settles readiness, so the card's automatic check still runs
  assert.match(src, /componentDidCatch\(e: Error, info: ErrorInfo\) \{\n[^\n]*\n\s+this\.props\.onError\?\.\(\);/);
  // round 2 MINOR-1: Python's reply to the automatic check goes through afterAutoCheck
  assert.match(src, /void send\("update\.check"\)\.then\(\(r\) => \{ auto\.current = afterAutoCheck\(auto\.current, r\.ok, r\.detail, Date\.now\(\)\); \}\);/);
  // review M-2: on the screen's data (a snapshot in the main phase), after the render, cancelled with the page
  assert.match(src, /const shown = screenHasData\(app\?\.phase, app !== null, useHas\(CH\.snapshot\)\);/);
  assert.match(src, /const id = setTimeout\(\(\) => \{ +\/\/ after this render was committed[^\n]*\n\s+r\.current = [^\n]*\n\s+void send\("update\.ready"\)/);
  assert.match(src, /\}, 0\);\n\s+return \(\) => clearTimeout\(id\);\n\s+\}, \[shown, promptOpen, tick, onSettled\]\);/);
  // review M-1: the card's automatic check waits until readiness is settled
  assert.match(src, /shouldAutoCheck\(u, phase, promptOpen, auto\.current, now, readied\)/);
  const py = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../msbot/ui/update_commands.py"), "utf8").replace(/\r\n/g, "\n");
  assert.match(py, /COMMANDS = \([^)]*"ready"[^)]*\)/);
  const host = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../msbot/ui/shell/host.py"), "utf8").replace(/\r\n/g, "\n");
  assert.match(host, /\("msbot\.ui\.update_commands", True\)/);                    // any phase: the account and chooser too
});

test("App.tsx mounts the update plugin once, outside the phase conditionals (review m-4: readiness depends on it)", () => {
  const app = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/App.tsx"), "utf8").replace(/\r\n/g, "\n");
  assert.match(app, /import\.meta\.glob<[^>]*>\("\.\/screens\/update\/index\.tsx", \{ eager: true \}\)/);
  const start = app.indexOf("export default function App()");
  assert.ok(start >= 0, "the App component");
  const body = app.slice(start);
  const ret = body.slice(body.indexOf("return ("));
  const mount = /^ *\{UpdatePlugin && <div id="app-update"><UpdatePlugin \/><\/div>\}\r?$/m;
  assert.match(ret, mount);
  assert.equal(app.match(/<UpdatePlugin \/>/g)?.length, 1, "mounted once");
  // the phase screens are chosen inside <div id="app-main">; the plugin is mounted after that div closed, at the
  // provider's top level, on a line of its own with no condition other than its presence
  const mainOpen = ret.indexOf('<div id="app-main"');
  const mainClose = ret.indexOf("</div>", mainOpen);
  const at = ret.search(mount);
  assert.ok(mainOpen >= 0 && mainClose > mainOpen && at > mainClose, "after the phase screens");
  assert.ok(at < ret.indexOf("</CtlCtx.Provider>"), "inside the root provider");
  const phaseLine = ret.split("\n").find((l) => l.includes("signin ?"));
  assert.ok(phaseLine && !phaseLine.includes("UpdatePlugin"), "not in the phase conditional");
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

test("UP-4: every failure code Python sends has a plain message and a next step", () => {
  const py = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../msbot/ui/update_commands.py"), "utf8").replace(/\r\n/g, "\n");
  const codes = new Set([...py.matchAll(/_err\(\s*"([a-z_]+)"/g), ...py.matchAll(/code, text = "([a-z_]+)"/g)].map((m) => m[1]));
  for (const c of ["unavailable", "farming", "signature", "manifest", "package", "apply", "manual_required", "changed",
    "rolled_back", "error", "relaunch"]) assert.ok(codes.has(c), `Python sends ${c}`);
  // "unavailable" stays quiet (not an update failure: a build without updates); "relaunch" comes with "ready"
  for (const c of [...codes].filter((x) => x !== "unavailable" && x !== "relaunch")) {
    const f = FAILURES[c];
    assert.ok(f, `a text for ${c}`);
    assert.ok(f.title && f.next.length > 10, c);
    const n = notice(at({ state: "failed", available_version: "1.0.1", error: { code: c, message: `the app's message for ${c}` } }))!;
    assert.equal(n.title, f.title); assert.equal(n.next, f.next);
    assert.ok(n.text.length > 10);
    // the app's own message is always shown: as the text, or under Details
    assert.ok(n.text.includes(`message for ${c}`) || n.details === `the app's message for ${c}`, c);
    // what it means for the installed version is said, except where the app's text says it (rollback, manual)
    if (!f.own) assert.match(n.text, /installed version is unchanged/, c);
  }
  assert.equal(notice(at({ error: { code: "unavailable", message: "m" } })), null);
  // no more than the code proves: "farming" is also an unreadable bot state (fail closed); "signature" is also a
  // missing or malformed signature, an unusable key or no verifier
  assert.doesNotMatch(FAILURES.farming.text, /Farming started/); assert.match(FAILURES.farming.text, /could not be read/);
  assert.match(FAILURES.farming.next, /farming is stopped and a map is open/);
  assert.match(FAILURES.signature.text, /could not be verified as signed by the MS Farm Bot update key/);
  assert.doesNotMatch(FAILURES.signature.text, /is not signed/);
  assert.match(FAILURES.signature.next, /If it is refused again, keep using your current version/);
  const r = notice(at({ state: "ready", available_version: "1.0.1", error: { code: "relaunch", message: "Start it again." } }))!;
  assert.deepEqual(r.actions, ["close_now"]); assert.match(r.text, /Start it again\./);
});
