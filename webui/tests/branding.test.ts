/* The 2026-12-14 rename (owner): VORQETIX is the product's DISPLAY name in the React interface. One constant
   (src/lib/brand.ts PRODUCT_NAME; screens/update/model.ts repeats it as APP_NAME because it has no imports); the
   former name stays only where it is an identifier or a fact outside the page. Python: tests/test_branding.py; the
   installer: tests/test_release_build.py. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { PRODUCT_NAME } from "../src/lib/brand.ts";
import { APP_NAME, FAILURES, READINESS_RUNNING } from "../src/screens/update/model.ts";
import { RAM_TASK_MANAGER } from "../src/screens/dashboard/resources.ts";

const WEBUI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => fs.readFileSync(path.join(WEBUI, rel), "utf8").replace(/\r\n/g, "\n");

function sources(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    return e.isDirectory() ? sources(p) : /\.(ts|tsx|html|css)$/.test(e.name) ? [p] : [];
  });
}

test("the display name is VORQETIX, one constant (the update model's copy pinned equal)", () => {
  assert.equal(PRODUCT_NAME, "VORQETIX");
  assert.equal(APP_NAME, PRODUCT_NAME);
  assert.match(FAILURES.signature.text, /signed by the VORQETIX update key/);
  assert.match(read("index.html"), /<title>VORQETIX<\/title>/);
  assert.match(read("src/App.tsx"), /<span className="app-shell__brand-name">\{PRODUCT_NAME\}<\/span>/);  // the sidebar
});

test("the former name is left only where it is an identifier or an outside fact", () => {
  const rel = (f: string) => path.relative(WEBUI, f).replace(/\\/g, "/");
  const left = sources(path.join(WEBUI, "src")).filter((f) => rel(f) !== "src/lib/brand.ts")    // its comment names it
    .flatMap((f) => read(rel(f)).split("\n").filter((l) => l.includes("MS Farm Bot")).map((l) => `${rel(f)}: ${l.trim()}`));
  assert.deepEqual(left.sort(), [
    // the Firebase emails' sender: the name set in the Firebase console (owner action), not by this page
    "src/screens/account/index.tsx: <Note>Not there? Check the spam folder. The link comes from the MS Farm Bot account service (Firebase).</Note>",
    // 0.1.4's published release notes, quoted as a preview fixture
    'src/screens/update/preview/fixtures.ts: "This version improves how MS Farm Bot updates itself.",',
    'src/screens/update/preview/fixtures.ts: "  MS Farm Bot goes back to the previous version by itself and tells you.",',
    // Python's refusal, matched by its exact text (a protocol token as well as a message)
    'src/screens/update/model.ts: export const READINESS_RUNNING = "MS Farm Bot is still recording its start - try again in a moment";',
  ].sort());
  assert.equal(READINESS_RUNNING, "MS Farm Bot is still recording its start - try again in a moment");
  // the Task Manager row is the process (MSFarmBot.exe), whose name does not change
  assert.match(RAM_TASK_MANAGER, /the app's MSFarmBot row/);
});
