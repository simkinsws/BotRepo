/* Keyboard Mapping C-8 (spec revision 3.3, 7.6): the wiring into the app. The Farming and Settings rows show the
   character's keys read-only as K-5 sends them, or K-5's "could not be read" note on null (never a key); the old key
   selects and their Save are gone; the route and its sidebar entry. Review fixes: a backend without Import disables
   "Import from game..." (MAJOR-1; the app's real backend offers it since C-7); the editor opened again restores a kept
   draft (MAJOR-2); the app's build carries no preview text (C-8's no-fixture-text check, MINOR-1). Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const KS = await import("../src/features/keyboard-mapping/state/keysSummary.ts");
const NOTE = "Your character's keys could not be read - see Keyboard Mapping";
const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("the row texts: the roles in the page's key words; K-5's note (never a key) on null", () => {
  assert.deepEqual(KS.attackRow("ctrl", null), { text: "L Ctrl", warn: false });
  assert.deepEqual(KS.attackRow(null, NOTE), { text: NOTE, warn: true });
  assert.deepEqual(KS.attackRow(undefined, undefined), { text: KS.NOT_SHOWN, warn: true });
  assert.deepEqual(KS.attackRow("", NOTE), { text: NOTE, warn: true });
  assert.deepEqual(KS.potionRow({ key: "delete", pct: 50 }), { text: "Delete below 50 % HP", warn: false });
  assert.deepEqual(KS.potionRow({ key: "", pct: 50 }), { text: "No HP potion", warn: false });
  assert.equal(KS.potionRow(null), null);
});

test("W1 fix round, owner item 2: the Farming switches use the Final check's customer names (labels only)", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const h = dec(c["farming, five switches"]), t = text(h);
  for (const l of ["Combat", "HP potions", "Faster monster recognition", "Jump to high ropes and ladders",
    "Keep walking when your character is hidden"]) {
    assert.match(t, new RegExp(`${l} `));
    assert.match(h, new RegExp(`aria-label="${l}"`));
  }
  assert.doesNotMatch(h, /R-B8|pre-pass|J2|jump-grab|occlusion recovery|located walk/i);
  assert.equal((h.match(/role="switch"/g) ?? []).length, 5);
});

test("render: Farming shows the attack key and the HP potion read-only, with no select and no per-map Save", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const ok = c["farming, character keys"];
  // 0.1.6 Farming UI round 2: the Keyboard Mapping hint is the Combat panel's last line (the link, or this hint where the
  // page is rendered without the app's page change); the HP potion row no longer repeats it
  assert.match(text(ok), /Attack key L Ctrl Your basic attack key\. Set in Keyboard Mapping\. Edit in Keyboard Mapping \(sidebar\)/);
  // 0.1.6 key scope P1: the character's keys name no map
  assert.match(text(ok), /HP potion key Delete below 50 % HP Your character's key and level, used on every map\. Set in Keyboard Mapping\./);
  assert.doesNotMatch(text(ok), /For FSoE|\(character keys\)/);
  for (const h of [ok, c["farming, keys unreadable"], c["farming, no HP potion"]]) {
    assert.doesNotMatch(h, /<select/);
    assert.doesNotMatch(h, /Save for this map|Attack key saved for this map/);
    assert.match(h, /Save farm settings/);                                  // attack range and tolerance stay editable
  }
  const bad = c["farming, keys unreadable"];
  assert.match(dec(bad), new RegExp(`<span class="text-warning">${NOTE}</span>`));
  assert.doesNotMatch(text(bad), /Attack key (L Ctrl|ctrl|X)\b/);
  assert.match(text(bad), /the HP potion setting is not shown/);
  assert.doesNotMatch(text(bad), /HP potion key/);
  assert.match(text(c["farming, no HP potion"]), /Attack key X .*HP potion key No HP potion/);   // Combat first (round 2, M5)
});

test("render: Settings shows the keys in the Character card, not in Bot settings; the note on null", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  assert.match(text(c["settings, character keys"]), /Character .*Keys Attack L Ctrl · Edit in Keyboard Mapping \(sidebar\)/);
  assert.doesNotMatch(text(c["settings, character keys"]), /Attack key/);
  const bad = c["settings, keys unreadable"];
  assert.match(dec(bad), new RegExp(`<span class="text-warning">Attack ${NOTE} · Edit in Keyboard Mapping \\(sidebar\\)</span>`));
  // the HP potion key and level too (spec 7.6), as the Farming screen shows them; left out when K-5 sends none
  assert.match(text(c["settings, HP potion"]), /Keys Attack L Ctrl · HP potion Delete below 50 % HP · Edit in Keyboard Mapping \(sidebar\)/);
  assert.match(text(c["settings, no HP potion key"]), /Keys Attack L Ctrl · HP potion No HP potion · Edit in Keyboard Mapping \(sidebar\)/);
  assert.doesNotMatch(text(c["settings, character keys"]), /HP potion/);
});

test("Settings route: the HP potion comes from the Farming screen's data (K-5's farming.smart_patrol.potion)", () => {
  const src = fs.readFileSync(new URL("../src/screens/index.tsx", import.meta.url), "utf8");
  assert.match(src, /<SettingsScreen d=\{d\} potion=\{pages\.farming\?\.smart_patrol\?\.potion \?\? null\} release=\{release\} \/>/);   // W1 R-10
});

test("route: its own sidebar entry 'Keyboard Mapping'; the screen reads its own data, not the pages channel", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const nav = JSON.parse(c.nav) as { nav: [string, string][]; screen: { title: string; subtitle: string } };
  assert.deepEqual(nav.nav.find(([k]) => k === "keyboard"), ["keyboard", "Keyboard Mapping"]);
  assert.equal(nav.screen.title, "Keyboard Mapping");
  // no pages data needed (pages null): the route renders the Keyboard Mapping screen, which asks the bot itself
  assert.equal(c.route, "true");
  assert.match(c["keyboard screen"], /^<KeysEditorHost\[variant=page\]>/);
});

test("developer-only pages (owner, 2026-12-10): no Monsters entry in a customer build; development keeps it", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const n = JSON.parse(c["nav by build"]) as { release: string[]; development: string[]; devOnly: string[] };
  assert.deepEqual(n.devOnly, ["monsters"]);
  assert.ok(!n.release.includes("monsters"), "no Monsters entry in a customer build");
  assert.deepEqual(n.development, n.release.slice(0, 2).concat(["monsters"], n.release.slice(2)), "development: unchanged");
  for (const k of ["dashboard", "farming", "maps", "keyboard", "alerts", "logs", "diagnostics"]) assert.ok(n.release.includes(k), k);
  const app = fs.readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  assert.match(app, /<nav className="app-shell__nav">\{navFor\(release\)\.map\(navItem\)\}<\/nav>/);
  // a page request for a developer-only page (?page=monsters, or a page chosen before the app info arrived) shows the Dashboard
  assert.match(app, /const page: PageKey = release && devOnly\(chosen\) \? "dashboard" : chosen;/);
  assert.doesNotMatch(app, /NAV\.map/);
  // no other customer entry to the Monster Wizard: its only button is on the Monsters page
  // (scan of every shipped source; the Monsters page itself, the calibration / Monster Wizard screens and the previews
  // are the developer side)
  const root = new URL("../src/", import.meta.url);
  const walk = (d: URL): string[] => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(new URL(`${e.name}/`, d)) : [new URL(e.name, d).pathname]);
  const files = walk(root).filter((p) => /\.tsx?$/.test(p) && !/\/preview\/|\/screens\/calibration\/|\/screens\/monsters\.tsx$/.test(p));
  assert.ok(files.length > 50, `${files.length} sources scanned`);
  for (const p of files) assert.doesNotMatch(fs.readFileSync(decodeURIComponent(p).replace(/^\/([A-Za-z]:)/, "$1"), "utf8"),
    /cmd="monster\.open"|"monster\.open"|setPage\("monsters"\)/, p);
});

test("wizard Keys step: the same editor (wizard variant) with its unsaved-keys question; no old selects, no old Save", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const k = c["wizard keys step"];
  assert.match(k, /<KeysEditorHost\[variant=wizard\]> <KeysLeaveQuestion> {2}<\/KeysLeaveQuestion> <\/KeysEditorHost>/);
  // W1 G-K4: one keys sentence - the editor's own lead line ("Your character's keys - used on every map"); the step's
  // duplicate note is gone
  assert.doesNotMatch(k, /Keys are your character's and are used on every map/);
  assert.match(k, /F12 is the emergency stop: it is reserved and never used for anything else\./);
  assert.match(k, /<ItemList>/);
  assert.doesNotMatch(k, /SelectInput|Save attack key|Save HP potion|Keys are saved for/);
});

// ------------------------------------------------------------------------------------------------ review fixes
/** the "Import from game..." button of a rendered editor */
const importButton = (h: string) => dec(h).match(/<button[^>]*km-import-btn[^>]*>/)?.[0] ?? "";

test("W1 fix round item 10 (M-1): with nothing saved for the character, Save is offered for the UNCHANGED keys, page and wizard", async () => {
  // the owner's clarification: a new customer on the defaults can confirm them (keysPageStore saveUnchanged: rev 0);
  // keys.save then writes the character keys file with the shown values (tests/test_keys_commands.py, M-1 test)
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const save = (h: string) => dec(h).match(/<button[^>]*data-ds-variant="primary"[^>]*>(?:(?!<\/button>).)*?Save(?:<span[^>]*>[^<]*<\/span>)?<\/button>/)?.[0] ?? "";
  for (const k of ["km never saved, unchanged", "km never saved, unchanged, wizard"]) {
    const b = save(c[k]);
    assert.ok(b, k);
    assert.doesNotMatch(b, /aria-disabled|data-ds-tip/, k);                          // enabled, no blocking reason
    assert.match(text(c[k]), /Not saved for your character yet\./, k);
  }
  const saved = save(c["km real backend"]);                                         // saved keys, unchanged: as before
  assert.match(saved, /aria-disabled="true"/); assert.match(saved, /data-ds-tip="No unsaved changes\."/);
});

test("0.1.6 key scope P1: the before-first-save banner names the map by its name; the MP potion line follows its status", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const t = text(c["km never saved, keys from a map"]);
  assert.match(t, /These keys come from the settings of Monkey Forest I \(100040101\)\. Save to use them on every map\./);
  assert.doesNotMatch(t, /map settings 100040101/);
  // round 4 N-k: no map - "the default keys" (the app's first_from_text; the page's own words for an older app's label)
  assert.match(text(c["km never saved, unchanged"]), /These keys come from the default keys\./);
  assert.doesNotMatch(text(c["km never saved, unchanged"]), /come from defaults/);
  // the MP potion role as the app sends it (MOCK_PAGE: not enabled in this build), the Farming switch's words
  for (const k of ["km real backend", "km never saved, keys from a map"]) {
    assert.match(text(c[k]), /MP potion Not enabled in this build/, k);
    assert.doesNotMatch(text(c[k]), /not authorized/i, k);
  }
  // round 4 R3-m1: the status text as is (never lowercased) and its real used state - the row is marked used only for "on"
  const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
  for (const st of K.MP_ROLE_STATUS) {
    const h = dec(c[`km MP potion ${st}`]);
    const w = K.whenUsed("mp_potion", { attack: "on", hp_potion: "on", mp_potion: st });
    const row = h.match(/<li class="km-role km-role--static" data-used="(true|false)"><span class="km-role__label">MP potion<\/span><span class="km-role__value">([^<]*)<\/span><\/li>/);
    assert.ok(row, st);
    assert.deepEqual([row![1], row![2]], [String(w.used), w.text], st);
    assert.equal(w.used, st === "on", st);
  }
  assert.match(text(c["km MP potion on"]), /MP potion Used while MP potions and HP potions are On/);
  assert.match(text(c["km MP potion no_mp_key"]), /MP potion Not used now: put your MP potion on one key/);
});

test("C-7: over the app's real backend 'Import from game…' is enabled, page and wizard; a backend without Import still disables it (MAJOR-1's rule)", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const RB = await import("../src/features/keyboard-mapping/state/realBindings.ts");
  for (const k of ["km real backend", "km real backend, wizard", "km preview backend"]) {
    const b = importButton(c[k]);
    assert.ok(b, k);
    assert.doesNotMatch(b, /aria-disabled|data-ds-tip/, k);
    assert.match(dec(c[k]), /Import from game…/);
  }
  // the rule stays for a backend without Import: disabled with its reason, and the dialog cannot open
  const off = importButton(c["km backend without import"]);
  assert.match(off, /aria-disabled="true"/);
  assert.ok(off.includes(`data-ds-tip="${RB.IMPORT_UNAVAILABLE}"`));
  const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
  const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");
  const io = { send: async () => ({ ok: false, detail: "x" }), subscribe: () => () => undefined };
  assert.equal(RB.realBackend(io).importAvailable, true);
  const s = { ...P.initialKeysState(M.MOCK_PAGE, M.MOCK_SAVED, M.MOCK_RECEIVED), importAvailable: RB.realBackend(io).importAvailable };
  assert.equal(P.keysReducer(s, { type: "import/open" }).importing!.step, "source");
  assert.equal(P.keysReducer({ ...s, importAvailable: false }, { type: "import/open" }).importing, null);
  const store = fs.readFileSync(new URL("../src/features/keyboard-mapping/state/keysPageStore.tsx", import.meta.url), "utf8");
  assert.match(store, /useReducer\(keysReducer, initial, \(i\) => \(\{ \.\.\.i, importAvailable: backend\.importAvailable \}\)\)/);
  // the app's host gives the editor the real backend (page and wizard: one host)
  const host = fs.readFileSync(new URL("../src/screens/keyboard.tsx", import.meta.url), "utf8");
  assert.match(host, /const backend = useMemo\(\(\) => realBackend\(io\), \[\]\);/);
  assert.match(host, /<KeysPageProvider key=\{attempt\} initial=\{initial\} backend=\{backend\}>/);
  // a refused load is said in the keys' own words ("open a map first" -> KEYS_NEED_MAP; NIT), page and wizard
  assert.match(host, /return status\(loadFailureText\(load\.detail\), \(\) => setAttempt\(\(n\) => n \+ 1\)\);/);
  // the calibration chip's tip is real wording (no preview text)
  assert.doesNotMatch(c["km real backend"], /placeholder in this preview/);
  assert.match(dec(c["km real backend"]), /Whether your character is calibrated\. Your keys are saved for this character and used on every map\./);
});

test("MAJOR-2: the editor opened again restores the kept draft with its unsaved bar; changed meanwhile: the changed-elsewhere state", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const status = (h: string) => dec(h).match(/km-status__text">([^<]*)/)?.[1];
  const saveButton = (h: string) => dec(h).match(/<button[^>]*data-ds-variant="primary"[^>]*>/)?.[0] ?? "";
  const same = c["km reopened, unchanged"];
  assert.equal(status(same), "1 unsaved change: attack key");
  assert.doesNotMatch(saveButton(same), /aria-disabled/);
  assert.doesNotMatch(text(same), /changed in another place/);
  const away = c["km reopened, changed elsewhere"];
  assert.equal(status(away), "1 unsaved change: attack key");                  // the draft is still there
  assert.match(text(away), /The saved keys were changed in another place while this page was closed\. Your unsaved changes are still here/);
  assert.match(text(away), /Load the saved keys/);
  assert.match(saveButton(away), /aria-disabled="true"/);                       // never saved over the newer keys
  assert.match(saveButton(away), /data-ds-tip="The keys were changed in another place: load the saved keys first\."/);
  // N-2: an edit keeps the warning and Save blocked until "Load the saved keys"
  const edited = c["km reopened, changed elsewhere, then edited"];
  assert.equal(status(edited), "2 unsaved changes: attack key, Q");
  assert.match(text(edited), /The saved keys were changed in another place while this page was closed\./);
  assert.match(text(edited), /Load the saved keys/);
  assert.match(saveButton(edited), /aria-disabled="true"/);
  assert.match(saveButton(edited), /data-ds-tip="The keys were changed in another place: load the saved keys first\."/);
  const landed = c["km reopened, saved meanwhile"];
  assert.equal(status(landed), "No unsaved changes.");
  assert.doesNotMatch(text(landed), /changed in another place/);
});

test("C-8 no-fixture-text check: the app's build carries no mock wording (any case), no preview wording, no mock item name", async (t) => {
  // the same check as `npm run check:bundle` (scripts/check-bundle.mjs: build, then check; never skips there); here it
  // skips without a production build or with one older than src
  const B = await import("../scripts/check-bundle.mjs");
  const files: string[] = B.bundleFiles();
  if (!files.length) { t.skip("no production build in msbot/ui/web/assets: `npm run check:bundle` builds and checks"); return; }
  // a build older than the sources says nothing about them
  const newest = (d: URL): number => fs.readdirSync(d, { withFileTypes: true })
    .reduce((m, e) => Math.max(m, e.isDirectory() ? newest(new URL(`${e.name}/`, d)) : fs.statSync(new URL(e.name, d)).mtimeMs), 0);
  const built = Math.min(...files.map((f) => fs.statSync(f).mtimeMs));
  if (newest(new URL("../src/", import.meta.url)) > built) { t.skip("the production build is older than src: `npm run check:bundle` builds and checks"); return; }
  assert.ok((await B.mockNames()).length >= 15);
  assert.deepEqual(await B.bundleProblems(files), []);
});

test("the build check itself: mock wording in any case outside the one allowed class name, preview wording, placeholder marks and mock names fail", async () => {
  const B = await import("../scripts/check-bundle.mjs");
  const dir = fs.mkdtempSync(`${(await import("node:os")).tmpdir()}/km-bundle-`);
  const file = (name: string, text: string) => { const f = `${dir}/${name}`; fs.writeFileSync(f, text); return f; };
  try {
    // C-7: only the picture frame's class name stays allowed (the stylesheet's; renaming it is a .css edit)
    const ok = file("ok.js", `className:"km-mock-pic",x:"km-mock-pic__frame",y:"km-mock-pic__bar",children:"Key settings"`);
    assert.deepEqual(await B.bundleProblems([ok]), []);
    // the two former mock TEXTS of the import dialog fail now, as do the spec's placeholder marks
    for (const bad of ["(mock picture)", "Mock picture of the game's key settings window", "const MOCK_PAGE=1", "Mock data", "(Mock picture)",
      "a mockup", "shows here (placeholder in this preview)", "Lucky Seven", "open the key settings window (‹menu path from the owner, A-6›)"]) {
      assert.equal((await B.bundleProblems([file("bad.js", `x="${bad}"`)])).length > 0, true, bad);
    }
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
  assert.deepEqual(B.MOCK_ALLOWED, ["km-mock-pic"]);
  const pkg = JSON.parse(fs.readFileSync(new URL("../package.json", import.meta.url), "utf8")) as { scripts: Record<string, string> };
  assert.equal(pkg.scripts["check:bundle"], "npm run build && node scripts/check-bundle.mjs");
  assert.equal(pkg.scripts.build, "tsc -b && vite build && node scripts/third-party-notices.mjs");   // the build is unchanged
});
