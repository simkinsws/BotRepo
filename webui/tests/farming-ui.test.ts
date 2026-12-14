/* 0.1.6 Farming UI (owner specification FARMING_UI_SPEC_2026-12-13.md, reference owner_reference_2026-12-13.png): the
   Farming page's layout, presentation only. The page's own header; the panels in reading, tab and one-column order
   (Combat, Session, Potions; the development-only Farming area first), the Advanced settings accordion (collapsed by
   default), the footer with the page's main Save and the real persistence model, the (i) beside every field label, the
   "Open Keyboard Mapping" link through the app's page change, the state word beside every switch, a capability not
   enabled in this build from the app's own texts only (owner correction, round 2), the MP / HP note only where the code
   has that dependency, the design-system scope and the owner's values, and nothing the page has no data or function for.
   The texts, commands and controls themselves are pinned by farming-combat-skill.test.ts and
   keyboard-mapping-wiring.test.ts. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, "\"");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const headings = (h: string, tag: "h2" | "h3") =>
  [...dec(h).matchAll(new RegExp(`<${tag} class="farming-panel-heading[^"]*"[^>]*>(?:<svg[\\s\\S]*?</svg>)?([^<]*)<`, "g"))].map((m) => m[1]);
const between = (h: string, a: string, b?: string) => { const i = h.indexOf(a); assert.ok(i >= 0, a); const j = b ? h.indexOf(b, i) : -1; return h.slice(i, j >= 0 ? j : undefined); };
const count = (h: string, re: RegExp) => (h.match(re) ?? []).length;
/* LF whatever the checkout's line ends (core.autocrlf=true writes CRLF; the "\n}\n" block ends below assume LF) */
const src = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8").replace(/\r\n/g, "\n");
const FOOTER = "<footer class=\"farming-footer\"";
const ADVANCED = "<section class=\"farming-advanced\"";
const RIGHT = "farming-right-column";
const NOT_ENABLED = "Not enabled in this build";
/* a switch followed by its words: [the switch's markup, its words] */
const switches = (h: string) => [...dec(h).matchAll(/(<button[^>]*role="switch"[^>]*>(?:(?!<\/button>)[^])*<\/button>)(?:<input[^>]*\/>)?<span class="farming-state[^"]*">([^<]*)<\/span>/g)]
  .map((m) => [m[1], m[2]] as const);
const tips = (h: string) => [...dec(h).matchAll(/data-ds-tip="([^"]*)"/g)].map((m) => m[1]);

async function render(): Promise<Record<string, string>> {
  const { renderCases } = await import("./design-system/render.mjs");
  return (await renderCases(undefined, "../farming-ui/cases.tsx")) as Record<string, string>;
}

test("the page is a design-system screen in its own scope, with the Keyboard Mapping V2 surfaces and one panel colour", async () => {
  for (const [k, h] of Object.entries(await render())) {
    assert.match(h, /^<div class="ds-root farming-scope km-editor"/, k);
    assert.match(h, /<div class="farming-page" data-cat="farm-panel">/, k);
  }
});

test("the page header (spec 4, M1): crossed swords, the title and the subtitle on the page; the shell keeps its pill and Emergency stop", async () => {
  for (const [k, h] of Object.entries(await render())) {
    assert.match(dec(h), /<div class="farming-page" data-cat="farm-panel"><header class="farming-page-header"><svg[^>]*farming-page-header__icon[^>]*>[^]*?<\/svg><div class="farming-page-header__text"><h1 class="farming-page-title">Farming<\/h1><p class="farming-page-subtitle">Configure your farming session\.<\/p><\/div><\/header>/, k);
    assert.equal(count(h, /<h1\b/g), 1, k);
  }
  // the shell draws no title for Farming (as for Keyboard Mapping); its freshness pill and Emergency stop are unchanged
  const app = src("../src/App.tsx");
  assert.match(app, /const ownTitle = keyboard \|\| page === "farming";/);
  assert.match(app, /\{!ownTitle && <h1 className="app-shell__header-title">/);
  assert.match(app, /\{!ownTitle && <div className="app-shell__header-subtitle">/);
  assert.match(app, /\{fresh && !history && <FreshPill f=\{fresh\} \/>\}/);   // History: its data is the history file, not the status
  // Session History (0.1.7): the Dashboard's full F12 note plus the Emergency stop every other screen keeps
  assert.match(app, /<div className="ml-auto">\{dashboard \? <F12Hint \/> : history \? \([\s\S]*?<F12Hint \/>\{latched \? <ResetEstopButton small label="Reset e-stop" className="shrink-0" \/> : <EstopButton small className="shrink-0" \/>\}[\s\S]*?\) : <EstopBar latched=\{latched\} \/>\}<\/div>/);
  // ...and the page keeps its title while its data is missing
  const idx = src("../src/screens/index.tsx");
  assert.match(idx, /const frame = \(n: ReactElement\) => \(k === "farming" \? <FarmingFrame>\{n\}<\/FarmingFrame> : n\);/);
  assert.match(idx, /if \(!pages\) return frame\(<Missing/);
  assert.match(idx, /if \(!d \|\| d\.error\) return frame\(<Missing/);
});

test("the panels in reading, tab and one-column order: Combat, Session, Potions; Advanced settings and the footer after them", async () => {
  const c = await render();
  assert.deepEqual(headings(c["customer"], "h2"), ["Combat", "Session", "Potions"]);
  assert.deepEqual(headings(c["development"], "h2"), ["Farming area", "Combat", "Session", "Potions"]);
  const h = c["customer"];
  const at = ["farming-combat-panel", RIGHT, "farming-session-panel", "farming-potions-panel", ADVANCED, FOOTER].map((k) => h.indexOf(k));
  assert.ok(at.every((i, n) => i > 0 && (n === 0 || i > at[n - 1])), `DOM order ${at}`);
  // the desktop grid: Combat in the first column, Session and Potions in the second (owner: about 46 / 54 %), by the DOM
  // order alone (no placement rule); one column below about 960 px of content (owner decision D-4)
  const css = src("../src/screens/farming/farming.css");
  assert.match(css, /\.farming-grid \{\s*display: grid;\s*grid-template-columns: minmax\(0, 0\.92fr\) minmax\(0, 1\.08fr\);/);
  assert.doesNotMatch(css, /\.farming-grid > \.farming-(combat-panel|right-column)/);
  assert.match(css, /@container farming \(max-width: 960px\) \{\s*\.farming-grid \{\s*grid-template-columns: minmax\(0, 1fr\);/);
  // without Smart Patrol's settings: no Session panel; without the combat skill's: Potions still (the HP row)
  assert.deepEqual(headings(c["customer, no Smart Patrol settings"], "h2"), ["Combat", "Potions"]);
  assert.deepEqual(headings(c["customer, no combat skill settings"], "h2"), ["Combat", "Session", "Potions"]);
});

test("Advanced settings: collapsed by default, one button that controls its region; only the settings that exist", async () => {
  for (const [k, h] of Object.entries(await render())) {
    const m = /<button type="button" class="farming-advanced-trigger" aria-expanded="false" aria-controls="([^"]+)"/.exec(h);
    assert.ok(m, `${k}: the trigger, collapsed`);
    const region = between(h, `id="${m![1]}"`, FOOTER);
    assert.match(region, new RegExp(`^id="${m![1].replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}" class="farming-advanced-body" hidden=""`), k);
    assert.match(text(between(h, ADVANCED, `id="${m![1]}"`)), /Advanced settings Platform tolerance, recognition, ropes & ladders, and other advanced options\./, k);
    assert.doesNotMatch(between(h, ADVANCED, `id="${m![1]}"`), /Unsaved/, k);       // nothing edited
  }
  const h = (await render())["customer"];
  const region = between(h, "class=\"farming-advanced-body\"", FOOTER);
  assert.deepEqual(headings(region, "h3"), ["Smart Patrol", "Basic attack"]);
  // the three advanced switches (the reference's "recognition, ropes & ladders") and the basic attack's values with their Save
  assert.equal(count(region, /role="switch"/g), 3);
  // round 4 m7: the unit in words, not "px"
  assert.match(text(region), /Attack range Range: automatic The basic attack is used on monsters within 70 pixels\. Platform tolerance \(pixels\) Save farm settings/);
  // the main grid's columns, equal heights
  const css = src("../src/screens/farming/farming.css");
  assert.match(css, /\.farming-advanced-body \{\s*display: grid;\s*grid-template-columns: minmax\(0, 0\.92fr\) minmax\(0, 1\.08fr\);\s*gap: 20px;\s*align-items: stretch;/);
});

test("every switch shows its state word from its actual state; a capability not enabled in this build shows that, off and disabled", async () => {
  for (const [k, h] of Object.entries(await render())) {
    const all = switches(h);
    assert.equal(all.length, count(h, /role="switch"/g), `${k}: every switch has its words`);
    for (const [sw, words] of all) {
      const on = /aria-checked="true"/.test(sw);
      if (words === NOT_ENABLED) {
        assert.ok(!on && /disabled=""/.test(sw), `${k}: ${sw}`);
      } else {
        assert.equal(words, on ? "Enabled" : "Disabled", `${k}: ${sw}`);
      }
    }
  }
  const h = (await render())["customer"];
  assert.equal(count(h, /role="switch"/g), 8);       // five capabilities, the skill, jump attacks, MP potions (as before)
  assert.match(text(between(h, "farming-combat-panel")), /^[^]*?Combat Enabled /);
});

test("not enabled in this build (M6, owner correction): ONLY from the capability's own state the app sends; both states", async () => {
  const c = await render();
  const label = (h: string, l: string) => switches(h).find(([sw]) => sw.includes(`aria-label="${l}"`));
  const CS = ["Use the combat skill", "Use jump attacks", "Use MP potions"];
  // the release side's texts (skill_live / jump_live / mp_live false): disabled, off, "Not enabled in this build"
  for (const l of CS) {
    const s = label(c["customer"], l);
    assert.ok(s, l);
    assert.equal(s![1], NOT_ENABLED, l);
    assert.match(s![0], /aria-checked="false"/, l);
    assert.match(s![0], /disabled=""/, l);
  }
  // the same build with the capabilities enabled (the test build's texts): the saved values, switchable, no such words
  for (const l of CS) {
    const s = label(c["customer, enabled in this build"], l);
    assert.ok(s, l);
    assert.equal(s![1], "Enabled", l);
    assert.match(s![0], /aria-checked="true"/, l);
    assert.doesNotMatch(s![0], /disabled=""/, l);
  }
  assert.doesNotMatch(text(c["customer, enabled in this build"]), new RegExp(NOT_ENABLED));
  // a run in progress disables them; the words stay the state (never "not enabled")
  for (const l of CS) assert.equal(label(c["customer, enabled in this build, running"], l)![1], "Enabled", l);
  // the words the page goes by are the app's (msbot/combat_config.py) and no build check decides it
  const py = src("../../msbot/combat_config.py");
  for (const s of ["This version does not use the combat skill yet.", "This version does not use jump attacks yet.",
    "MP potions are not used in this version.", "it uses this skill while MP allows; otherwise your Attack key."]) {
    assert.ok(py.includes(s), s);
  }
  const tsx = src("../src/screens/farming.tsx");
  const inert = between(tsx, "function inertOf(", "\n}\n");
  assert.doesNotMatch(inert, /release|TEST_BUILD|test build|live/i);
  assert.match(inert, /cs\.skillUseText\.startsWith\(NOT_USED\.skill\)/);           // re-check R2-M1
  assert.match(inert, /cs\.text\.includes\(NOT_USED\.skill\)/);
  assert.match(inert, /cs\.jumpText\.startsWith\(NOT_USED\.jump\)/);
  assert.match(inert, /cs\.mpText\.endsWith\(NOT_USED\.mp\)/);
  // the DRAFT texts: the current build only - never the release scope's wording; the app's "not used in this version"
  // sentences appear neither on the page nor in the (i) (re-check R2-M2), beside a switch that says "Not enabled in this
  // build"; the rest of the app's line (the key, a problem) stays in the (i)
  for (const [k, h] of Object.entries(c)) {
    assert.doesNotMatch(text(h), /Not available in this version|not authorized|outstanding V1/, k);
    assert.doesNotMatch(text(h), /does not use the combat skill yet|does not use jump attacks yet|MP potions are not used in this version/, k);
    for (const t of tips(h)) assert.doesNotMatch(t, /does not use the combat skill yet|does not use jump attacks yet|MP potions are not used in this version/, `${k}: ${t}`);
  }
  const tc = tips(c["customer"]);
  assert.ok(tc.includes("The attack skill the bot may use in combat. Only skills that are on a key in Keyboard Mapping are listed."));
  assert.ok(tc.some((t) => t.endsWith("not enabled in this build. When the bot attacks, it attacks standing.")));
  assert.ok(tc.some((t) => t.endsWith("not enabled in this build. Blue Potion on key End.")));
  assert.equal(tc.filter((t) => t.includes("This capability is still being tested and is not enabled in this build.")).length, 3);
  assert.equal(tips(c["customer, enabled in this build"]).filter((t) => t.includes("not enabled in this build")).length, 0);
  // re-check R2-M1: no skill saved - the state still comes from the app ("skill_use_text"), never "Enabled" for a skill
  // the build does not use; with the test build's text the switch is the ordinary one (disabled while "None" is chosen)
  const none = label(c["customer, no skill saved"], "Use the combat skill")!;
  assert.equal(none[1], NOT_ENABLED);
  assert.match(none[0], /aria-checked="false"/); assert.match(none[0], /disabled=""/);
  assert.match(text(c["customer, no skill saved"]), /Combat skill None Lucky Seven - key A No combat skill chosen\. When the bot attacks, it uses your Attack key\./);
  const usable = label(c["customer, no skill saved, enabled in this build"], "Use the combat skill")!;
  assert.equal(usable[1], "Disabled");
  assert.match(usable[0], /aria-checked="false"/); assert.match(usable[0], /disabled=""/);
  assert.doesNotMatch(text(c["customer, no skill saved, enabled in this build"]), new RegExp(NOT_ENABLED));
});

test("an (i) with the design system's tooltip beside every field label: keyboard focus, a name, a short customer text", async () => {
  for (const [k, h] of Object.entries(await render())) {
    const labels = count(h, /<span class="farming-field-label">/g);
    assert.ok(labels > 0, k);
    assert.equal(count(dec(h), /<span class="farming-field-label">[^<]*<\/span><span class="farming-info" tabindex="0" role="img" aria-label="[^"]+" data-ds-tip="[^"]+">/g), labels, k);
    for (const t of tips(h)) assert.doesNotMatch(t, /R-B8|pre-pass|J2|jump-grab|occlusion|located walk|native|constant|authoriz|V1/i, `${k}: ${t}`);
  }
  // the design system's tooltip (DsScope's layer shows [data-ds-tip] on pointer and focus)
  assert.match(src("../src/screens/farming.tsx"), /tabIndex=\{0\} role="img" aria-label=\{`\$\{label\}: \$\{text\}`\} \{\.\.\.tip\(text\)\}/);
});

test("the Combat panel: its switch in the header, the skill rows, jump attacks, the attack key on a keycap and the Keyboard Mapping link", async () => {
  const c = await render();
  const h = c["customer"];
  const combat = between(h, "farming-combat-panel", RIGHT);
  assert.match(combat, /<div class="farming-panel-header">[^]*?aria-label="Combat"[^]*?<\/div><div class="farming-panel-body">/);
  // the skill (with the app's line, a real condition here), its on / off switch on its own row, then the level, range and jumps
  assert.match(text(combat), /Combat skill None Lucky Seven - key A Lucky Seven on key A is saved\. .*Use the combat skill Not enabled in this build Keen Eyes level .*Skill range about 290 px \(estimate\) Jump attacks Not enabled in this build Attack while jumping where the platform leaves room\. /);
  assert.match(combat, /<span class="farming-keycap">L Ctrl<\/span>/);
  // round 4 R3-m2: neutral words, true before and after the first Keyboard Mapping save
  assert.match(text(combat), /Attack key L Ctrl Your basic attack key\. Set in Keyboard Mapping\. /);
  for (const [k, x] of Object.entries(c)) assert.doesNotMatch(text(x), /attack key saved in Keyboard Mapping/, k);
  // the visible switch words are gone (M4): the switch's name is its aria-label
  assert.doesNotMatch(text(h), /Use jump attacks|Use MP potions/);
  // a saved skill the build uses: one short line, the app's sentence in the (i)
  const live = between(c["customer, enabled in this build"], "farming-combat-panel", RIGHT);
  assert.match(text(live), /Combat skill None Lucky Seven - key A Used in combat while MP allows; otherwise your Attack key\. Use the combat skill Enabled /);
  assert.ok(tips(live).some((t) => t.endsWith("When Smart Patrol attacks with combat on, it uses this skill while MP allows; otherwise your Attack key.")));
  // the link: the app's own page change (Screen -> FarmingScreen openKeyboard); without it, the plain hint - never a dead link
  const link = between(c["customer, with the app's page change"], "farming-combat-panel", RIGHT);
  assert.match(dec(link), /<div class="farming-link-row"><button type="button" class="farming-link"><svg[^]*?<\/svg><span class="farming-link__text">Open Keyboard Mapping<\/span><svg[^]*?<\/svg><\/button><\/div>/);
  assert.match(text(combat), /Edit in Keyboard Mapping \(sidebar\)/);
  assert.doesNotMatch(h, /farming-link"|Open Keyboard Mapping/);
  const idx = src("../src/screens/index.tsx");
  assert.match(idx, /case "farming": return <FarmingScreen d=\{d\} release=\{release\} openKeyboard=\{go && \(\(\) => go\("keyboard"\)\)\} \/>;/);
  assert.match(src("../src/App.tsx"), /release=\{release\} go=\{setPage\}/);
  // the attack key is the character's saved key, never a fixed one
  assert.match(c["development"], /<span class="farming-keycap">L Ctrl<\/span>/);
  for (const [k, x] of Object.entries(c)) assert.doesNotMatch(x, /<a\b/, k);
});

/* round 4 R3-m3 (D-2): the line under the skill describes the SAVED skill; while the choice or its switch differs from it
   (an interaction: pinned in the source; the renders show the saved state), it says "Not saved yet." and the (i) carries
   no saved-state line - the app's line returns after Save (the payload reloads the form) */
test("round 4: the skill line under an unsaved choice says so, never the saved state's line", async () => {
  const s = src("../src/screens/farming.tsx");
  assert.match(s, /export const SKILL_NOT_SAVED = "Not saved yet\.";/);
  assert.match(s, /const skillDraft = skill !== first \|\| \(!none && on\) !== \(first !== NO_SKILL && cs\.enabled\);/);
  assert.match(s, /const shown = skillDraft \? SKILL_NOT_SAVED : used \?/);
  assert.match(s, /info=\{withApp\(TIP\.skill, !skillDraft && shown !== skillApp \? skillApp : null\)\}/);
  assert.match(s, /className=\{line\.warn && !skillDraft \? "text-\[12\.5px\] text-warning" : "farming-setting-description"\}/);
  // the saved state (every render): the app's line, never "Not saved yet."
  for (const [k, x] of Object.entries(await render())) assert.doesNotMatch(text(x), /Not saved yet\./, k);
});

test("Potions: the HP row with its switch, the saved key on a keycap and its level; the MP row with its switch, key and level", async () => {
  const c = await render();
  const h = c["customer"];
  const hp = between(h, "farming-potion-row farming-potion-row--hp", "farming-potion-row farming-potion-row--mp");
  assert.match(hp, /class="lucide[^"]* farming-hp-icon"/);
  assert.match(hp, /aria-label="HP potions"/);
  assert.match(hp, /<span class="farming-keycap">Delete<\/span><span class="farming-value">below 50 % HP<\/span>/);
  // 0.1.6 key scope P1: the character's key and level, used on every map - no map named
  assert.match(text(hp), /HP potions Enabled HP potion key Delete below 50 % HP Your character's key and level, used on every map\. Set in Keyboard Mapping\./);
  assert.doesNotMatch(text(hp), /FSoE|100040000|character keys/);
  // MP: the key from the app's own MP potion lookup (state "ok", one key), the rest of the app's line in the (i)
  const mp = between(h, "farming-potion-row farming-potion-row--mp", ADVANCED);
  assert.match(mp, /class="lucide[^"]* farming-mp-icon"/);
  // round 4 R3-M2: the level box on the key's line, the HP row's pattern ("MP potion key [End] below [box] % MP")
  assert.match(mp, /<span class="farming-potion-key"><span class="farming-help-text">MP potion key<\/span><span class="farming-keycap">End<\/span><span class="farming-value">below<\/span><input[^>]*aria-label="MP potion level \(%\)"[^>]*\/><span class="farming-value">% MP<\/span><\/span>/);
  // 0.1.6 key scope P2: the character's level (none saved here: the box is empty; disabled in this build: no placeholder)
  assert.match(text(mp), /MP potions Not enabled in this build MP potion key End below % MP This map's level \(20 %\): none saved for your character\./);
  assert.doesNotMatch(text(mp), /MP potion level/);                                  // one line: no second label
  assert.doesNotMatch(text(mp), /FSoE|100040000|its map settings/);
  assert.ok(tips(mp).some((t) => t.endsWith("not enabled in this build. Blue Potion on key End.")));
  // never the same fact twice (M4): the Smart Patrol MP line only where the combat settings show no MP row
  assert.doesNotMatch(text(mp), /MP potions: /);
  assert.equal(count(text(c["customer, no combat skill settings"]), /MP potions: not enabled in this build/g), 1);
  // not exactly one key: no keycap, the app's whole line (it names the problem)
  const several = between(c["customer, MP potion on several keys"], "farming-potion-row farming-potion-row--mp", ADVANCED);
  assert.doesNotMatch(several, /farming-keycap/);
  assert.match(text(several), /MP potion level below % MP This map's level \(20 %\): none saved for your character\. MP potions are on several keys \(End, 1\)\./);
});

/* 0.1.6 key scope P2 (owner-approved): the MP potion level is the character's (combat.json "mp_potion_pct"), edited beside
   the MP potion switch and saved with Save combat settings; none saved = the map's level, said so; release builds: the
   box is disabled like the switch ("Not enabled in this build") and its value is kept. */
const MP_BOX = /<input[^>]*aria-label="MP potion level \(%\)"[^>]*\/>/;
test("P2: the MP potion level control - the character's level, the map's as the fallback, disabled where not enabled", async () => {
  const c = await render();
  const row = (k: string) => between(c[k], "farming-potion-row farming-potion-row--mp", ADVANCED);
  // release, none saved: disabled, empty, no placeholder (round 4 R3-m4: a disabled box shows none), the source said
  let box = row("customer").match(MP_BOX)![0];
  assert.match(box, /disabled=""/); assert.match(box, /value=""/); assert.doesNotMatch(box, /placeholder=/);
  assert.match(box, /min="1"/); assert.match(box, /max="95"/); assert.match(box, /step="1"/);       // N-i: whole numbers
  assert.match(box, /class="ds-input farming-number"/); assert.doesNotMatch(box, /aria-invalid/);
  // release, saved: the character's level shown (kept, never changed by the page)
  box = row("customer, character MP level saved").match(MP_BOX)![0];
  assert.match(box, /disabled=""/); assert.match(box, /value="30"/); assert.doesNotMatch(box, /placeholder=/);
  assert.match(text(row("customer, character MP level saved")), /MP potion key End below % MP Your character's level, the same on every map\./);
  assert.doesNotMatch(text(row("customer, character MP level saved")), /This map's level|FSoE|100040000/);
  // the test build: editable, with its saved state; the map's level as the enabled box's placeholder
  box = row("customer, enabled in this build").match(MP_BOX)![0];
  assert.doesNotMatch(box, /disabled=""/); assert.match(box, /value=""/); assert.match(box, /placeholder="20"/);
  assert.match(text(row("customer, enabled in this build")), /MP potions Enabled MP potion key End below % MP This map's level \(20 %\): none saved for your character\./);
  box = row("customer, enabled in this build, character MP level saved").match(MP_BOX)![0];
  assert.doesNotMatch(box, /disabled=""/); assert.match(box, /value="30"/);
  box = row("customer, enabled in this build, running").match(MP_BOX)![0];
  assert.match(box, /disabled=""/); assert.doesNotMatch(box, /placeholder=/);                        // a run: no change
  // the map's settings not available: no placeholder guessed, the fact said
  box = row("customer, enabled in this build, map settings not available").match(MP_BOX)![0];
  assert.doesNotMatch(box, /placeholder=/);
  assert.match(text(row("customer, enabled in this build, map settings not available")),
    /This map's level: none saved for your character\. The map's settings are not available\./);
  // an app that sends no level: the former read-only line (the map's level genuinely applies there)
  const old = row("customer, an app that sends no MP level");
  assert.doesNotMatch(old, MP_BOX);
  assert.match(text(old), /MP potion key End below 20 % MP For FSoE \(100040000\) \(its map settings\)\./);
  // the (i): where the level is set and which applies; never "the level in the map's settings"; round 4 NIT-7: "until you
  // save one" only where the box can be saved (never in this build's disabled box)
  assert.ok(tips(row("customer, enabled in this build")).some((t) => t.startsWith(
    "Drinks your MP potion when MP falls below the level, while HP potions are on. The key is set in Keyboard Mapping. The level is your character's, the same on every map; until you save one, the map's level applies.")));
  for (const k of ["customer", "customer, character MP level saved"]) {
    assert.ok(tips(row(k)).some((t) => t.startsWith("Drinks your MP potion when MP falls below the level, while HP potions are on. "
      + "The key is set in Keyboard Mapping. A level saved for your character is used on every map; otherwise the map's level.")), k);
    assert.ok(!tips(row(k)).some((t) => /until you save/.test(t)), k);
  }
  for (const [k, x] of Object.entries(c)) assert.doesNotMatch(dec(x), /the level in the map's settings/, k);
  // the source: the box is part of the ONE combat save, dirty while it differs, refused on the page when not acceptable
  const s = src("../src/screens/farming.tsx");
  assert.match(s, /const mpLevel = mpLevelArg\(cs, mpBox\);/);
  assert.match(s, /\|\| !mpLevel\.ok \|\| mpLevel\.value !== cs\.mpLevel;/);
  assert.match(s, /if \(!mpLevel\.ok\) \{ setMsg\(local\(MP_LEVEL_REFUSED\)\); return; \}/);
  assert.match(s, /combatSaveArgs\(cs, skill, on, level, jump, mp, mpLevel\.value\)/);
  assert.match(s, /const boxOff = running \|\| inert\.mp;/);
  assert.match(s, /disabled=\{boxOff\} aria-label="MP potion level \(%\)"/);
  assert.match(s, /placeholder=\{cs\.mpLevel == null && !boxOff \? fallback : undefined\}/);
  // round 4 N-h: a value the page refuses marks the box itself (the design system's invalid border, over the select surface)
  assert.match(s, /aria-invalid=\{!mpLevel\.ok \|\| undefined\}/);
  assert.match(src("../src/screens/farming/farming.css"),
    /\.farming-scope \.ds-input\.farming-number\[aria-invalid="true"\]:not\(:disabled\) \{\s*border-color: var\(--ds-danger\);\s*\}/);
  assert.match(s, /\$\{cs\.mpPotions\}\|\$\{cs\.mpLevel\}\|/);                    // a saved level reloads the form
});

test("the MP / HP note only when MP potions are on and HP potions are off (the code's dependency: combat_config MP_USED)", async () => {
  const c = await render();
  const NOTE = /MP potions currently require HP potions to be enabled\./;
  const py = src("../../msbot/combat_config.py");
  assert.match(py, /while HP potions are on/, "the dependency still exists in the app");
  assert.match(text(c["customer, MP potions on and HP potions off"]), NOTE);
  assert.match(c["customer, MP potions on and HP potions off"], /<div class="farming-warning" role="status">/);
  for (const k of ["customer", "customer, MP potions off and HP potions off", "customer, no Smart Patrol settings", "customer, no combat skill settings",
    "customer, not enabled, MP potions on and HP potions off"]) {
    assert.doesNotMatch(text(c[k]), NOTE, k);
  }
});

test("Session: the approved duration choice; Custom shows the minutes box and Set; the first run's 5 minutes", async () => {
  const c = await render();
  const s = between(c["customer"], "farming-session-panel", "farming-potions-panel");
  assert.match(s, /aria-label="Session duration"/);
  assert.doesNotMatch(s, /Session duration in minutes/);
  const custom = between(c["customer, custom session length"], "farming-session-panel", "farming-potions-panel");
  assert.match(custom, /type="number" min="1" max="300" step="1" aria-label="Session duration in minutes"[^>]*value="255"/);
  assert.match(text(custom), /minutes Set/);
  const first = between(c["customer, first run (5 minutes)"], "farming-session-panel", "farming-potions-panel");
  assert.match(first, /aria-label="Session duration in minutes"[^>]*value="5"/);
  for (const x of [s, custom, first]) assert.doesNotMatch(x, /Unsaved/);
});

test("the footer: the real persistence model in words, one main Save; an Unsaved mark beside every save that waits for its button", async () => {
  const c = await render();
  const f = between(c["customer"], FOOTER);
  assert.match(text(f), /Combat, HP potion and advanced switches save at once\. Skill, jump attack and MP potion changes are kept only after you save them\./);
  assert.match(f, /<button[^>]*class="[^"]*ds-btn--primary[^"]*farming-save-button[^"]*"[^>]*>[^]*?Save combat settings<\/button>/);
  assert.doesNotMatch(f, /Unsaved changes/);
  assert.equal(count(c["customer"], /farming-save-button/g), 1);
  // without the combat skill's settings: no main Save, only the immediate saves' sentence
  const noCs = between(c["customer, no combat skill settings"], FOOTER);
  assert.doesNotMatch(noCs, /farming-save-button|Save combat settings|kept only after/);
  assert.match(text(noCs), /save at once\./);
  // without Smart Patrol's settings: only the combat sentence
  assert.doesNotMatch(text(between(c["customer, no Smart Patrol settings"], FOOTER)), /save at once/);
  // M7: the edits that wait for a button show "Unsaved" beside it (their saved values are the app's)
  const tsx = src("../src/screens/farming.tsx");
  assert.match(tsx, /const minutesDirty = !!sp && draft\.length === CUSTOM_MINUTES && draft\.minutes\.trim\(\) !== String\(sp\.minutes\);/);
  assert.match(tsx, /\{minutesDirty && <span className="farming-unsaved" role="status">Unsaved<\/span>\}/);
  assert.match(tsx, /const farmDirty = farm\.tol !== d\.combat\.platform_tol_px \|\| \(!release && farm\.range !== d\.combat\.attack_range_px\);/);
  assert.match(tsx, /\{dirty && <span className="farming-unsaved" role="status">Unsaved<\/span>\}/);
  assert.match(tsx, /\{farmDirty && <span className="farming-unsaved">Unsaved<\/span>\}/);
  assert.match(tsx, /\{p\?\.dirty && <span className="farming-unsaved" role="status">Unsaved changes<\/span>\}/);
});

test("a run in progress: the page's refusal note as a warning banner; the controls and the main Save disabled as before", async () => {
  const c = await render();
  for (const k of ["customer, running", "customer, enabled in this build, running"]) {
    const h = c[k];
    assert.match(h, /class="ds-alert ds-alert--warning" role="status"><svg[^>]*>.*?<\/svg>Smart Patrol is running - stop it to change these settings\./s, k);
    for (const l of ["Combat", "HP potions", "Use jump attacks", "Use MP potions", "Use the combat skill"]) {
      assert.match(h, new RegExp(`aria-label="${l}"[^>]*disabled=""|disabled=""[^>]*aria-label="${l}"`), `${k}: ${l}`);
    }
    assert.match(h, /<button[^>]*disabled=""[^>]*farming-save-button|<button[^>]*farming-save-button[^>]*disabled=""/, k);
  }
});

test("the emergency stop: the header's (shell); on the page only while it is ACTIVE, with Reset and the F12 sentence", async () => {
  const c = await render();
  assert.doesNotMatch(text(c["customer"]), /Emergency stop/);
  const on = c["customer, emergency stop active"];
  assert.match(on, /class="ds-alert farming-estop" role="status"/);          // the danger tone is the banner's default
  assert.match(text(on), /Emergency stop ACTIVE - F12 pressed\. Stops farming and sends a release for every held key at once\. .*The F12 key does the same during a run\./);
  assert.match(text(on), /Reset emergency stop/);
});

test("nothing the page has no data or function for: no summary, timestamp, Start, statistics, bars or art", async () => {
  for (const [k, h] of Object.entries(await render())) {
    const t = text(h);
    assert.doesNotMatch(t, /Farming Summary|Current Setup|UPDATED|ago\b|Last saved|EXP|CPU|Engine:|Recognition:|System Status|Profile:/, k);
    assert.doesNotMatch(h, />\s*(?:<svg[^]*?<\/svg>)?\s*(?:Start|Pause|Stop)\s*</, k);
    assert.doesNotMatch(h, /<img\b|<picture\b|url\(|<a\b|role="progressbar"/, k);
  }
});

test("the owner's values: declared once on .farming-page, used through var(--farm-*)", () => {
  const css = src("../src/screens/farming/farming.css");
  for (const v of ["--farm-bg-dark: #08091f;", "--farm-panel-bg: #15132f;", "--farm-purple: #a855f7;", "--farm-text: #f5f2ff;",
    "--farm-divider: rgba(157, 126, 207, 0.19);", "--farm-hp: #ff518d;", "--farm-mp: #32bdff;", "--farm-warning: #edbc48;", "--farm-radius: 15px;",
    "--farm-fs-page-title: 30px;"]) {
    assert.equal(css.split(v).length - 1, 1, v);
  }
  assert.match(css, /\.farming-panel \{[^}]*border-radius: var\(--farm-radius\);[^}]*background: var\(--farm-panel-fill\);[^}]*box-shadow: var\(--farm-panel-shadow\);/);
  assert.match(css, /\.farming-page-title \{[^}]*font-size: var\(--farm-fs-page-title\);\s*font-weight: 750;/);
  assert.match(css, /@container farming \(max-width: 540px\)/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  assert.doesNotMatch(css, /backdrop-filter|blur\(|@keyframes|animation:/);
});
