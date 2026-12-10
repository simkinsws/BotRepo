/* Keyboard Mapping, the owner's final corrections (2026-12-09): the emergency stop stays reachable (the item picker
   never covers an emergency-stop region; the import dialog carries the app's shared EstopBar in every step, which sends
   estop.trigger); original item art keeps its proportions (object-fit: contain, only on the keycap and item-name
   images); the picker's search field takes the focus once shown, and its category row (All / Skills / Potions / Buffs /
   Functions, from each entry's kind) combines with the search; the tooltips (an assigned key names its item; a cut nav
   label shows in full). The real-renderer checks (Qt WebEngine) are in the evidence folder. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const C = await import("../src/features/keyboard-mapping/state/itemCatalog.ts");
const MC = await import("../src/features/keyboard-mapping/preview/mockCatalog.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");
const read = (rel: string) => fs.readFileSync(new URL(`../${rel}`, import.meta.url), "utf8").replace(/\r\n/g, "\n");   // (CRLF checkouts)
const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, '"');
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const cat = MC.MOCK_CATALOG;
const ids = (g: { items: { id: string }[] }[]) => g.flatMap((x) => x.items.map((i) => i.id));

let rendered: Record<string, string> | null = null;
async function cases(): Promise<Record<string, string>> {
  const { renderCases } = await import("./design-system/render.mjs");
  return (rendered ??= (await renderCases(undefined, "../keyboard-mapping-final/cases.tsx")) as Record<string, string>);
}
const dialogOf = (h: string) => h.slice(h.indexOf('role="dialog"'));
const footOf = (h: string) => { const d = dialogOf(h); return d.slice(d.indexOf("ds-dialog__foot")); };
/** the shared EstopBar as rendered inside the footer (its wrapper's content) */
const estopIn = (h: string) => dec(footOf(h)).match(/<div class="km-import__estop" data-estop-zone="">(.*?)<\/div><button/)?.[1] ?? "";
const scopeContent = (h: string) => dec(h).replace(/^<div[^>]*class="ds-root[^"]*"[^>]*>/, "").replace(/<\/div>$/, "");

// ================================================================================================ 1. emergency stop
test("Import: every step's footer carries the app's shared EstopBar first (F12 notice + Emergency stop), the same markup as the header's", async () => {
  const c = await cases();
  const bar = scopeContent(c["estop bar"]);
  assert.match(bar, /F12 stops a run/);
  assert.match(bar, /<button[^>]*data-ds-variant="danger"[^>]*>.*Emergency stop<\/span><\/button>/);
  for (const k of ["import, source", "import, level 1", "import, review"]) {
    const foot = dec(footOf(c[k]));
    assert.ok(foot.startsWith('ds-dialog__foot"><div class="km-import__estop" data-estop-zone="">'), `${k}: the e-stop comes first in the footer`);
    assert.equal(estopIn(c[k]), bar, `${k}: the shared control, unchanged`);
    assert.match(text(foot), /Cancel/, k);
  }
  assert.match(text(footOf(c["import, level 1"])), /F12 stops a run Emergency stop Choose another picture Cancel Apply to keys/);
  assert.match(text(footOf(c["import, review"])), /F12 stops a run Emergency stop Choose another picture Cancel Apply to keys/);
  // latched: the shared Reset e-stop instead (the header's rule), never a second Emergency stop
  const latched = scopeContent(c["estop bar, latched"]);
  assert.match(latched, /Reset e-stop/);
  for (const k of ["import, source, latched", "import, level 1, latched"]) {
    assert.equal(estopIn(c[k]), latched, k);
    assert.doesNotMatch(estopIn(c[k]), /Emergency stop/, k);
  }
});

test("Import: the one remaining source fills the full width (owner, 2026-12-10); the rest of the source style unchanged", async () => {
  const page = read("src/features/keyboard-mapping/styles/keyboardMapping.page.css");
  assert.deepEqual(page.match(/^\.km-sources \{[^}]*\}$/gm), [".km-sources { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }"]);
  assert.equal(page.match(/km-sources/g)?.length, 1, "no other rule (or breakpoint) for the group");
  const c = await cases();
  const html = dec(c["import, source"]);
  assert.equal(html.match(/class="km-source"/g)?.length, 1, "one source button in the group");
});

test("Import: the dialog reuses the shared control and command path (no new e-stop implementation, no command of its own)", async () => {
  const src = read("src/features/keyboard-mapping/dialogs/ImportDialog.tsx");
  assert.match(src, /^import \{ EstopBar, useCtl \} from "@\/components\/controls";$/m);
  assert.match(src, /<EstopBar latched=\{latched\} \/>/);
  assert.match(src, /const latched = !!useCtl\(\)\?\.latched;/);
  for (const k of ["source", "review", "level1"]) assert.ok(src.includes("{estop}"), k);
  assert.equal(src.match(/foot = <>\{estop\}/g)?.length, 3, "first in the footer of all three steps");
  const code = src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/[^\n]*/g, "$1");     // without comments
  assert.doesNotMatch(code, /estop\.(?:trigger|reset)|\bact\(|\bsend\(|bridge\//);
  // the shared button: the command it writes when pressed
  const c = await cases();
  const lines = JSON.parse(c["estop command"]) as string[];
  assert.equal(lines.length, 1);
  const sent = JSON.parse(lines[0].replace(/^MSBOT_CMD /, "")) as { cmd: string; args: unknown };
  assert.equal(sent.cmd, "estop.trigger");
  assert.deepEqual(sent.args, {});
  // the dialog never gives it the first focus (a danger action), Tab reaches it: the dialog's rule, unchanged
  const dialog = read("src/components/ui/dialog.tsx");
  assert.match(dialog, /const ACTION = '\[data-ds-variant="primary"\], \[data-ds-variant="success"\], \[data-ds-variant="warning"\], \[data-ds-variant="danger"\]';/);
});

test("the app header is an emergency-stop region; the picker keeps its band clear of the regions of its own layer", () => {
  const app = read("src/App.tsx");
  assert.match(app, /<div className="app-shell__header" data-estop-zone="">/);
  const src = read("src/features/keyboard-mapping/components/ItemPicker.tsx");
  assert.match(src, /document\.querySelectorAll<HTMLElement>\("\[data-estop-zone\]"\)/);
  assert.match(src, /\(layer \? layer\.contains\(z\) : !z\.closest\("\.ds-dialog"\)\)/);
});

test("placement: never over a region; below when it fits, else above, else the larger side with the height limited (the list scrolls)", async () => {
  const { popoverBand, placePopover } = await import("../src/features/keyboard-mapping/components/placement.ts");
  assert.match(read("src/features/keyboard-mapping/components/ItemPicker.tsx"),
    /const at = placePopover\(r, h, popoverBand\(r, zones, window\.innerHeight\), Number\.isFinite\(cap\) \? cap : h\);/);
  const header = { top: 0, bottom: 59 };
  // the compact window (1000 x 800): a key's "Choose item…" low on the page; the picker (520 px) used to cover the header
  const r = { top: 540, bottom: 572 };
  const band = popoverBand(r, [header], 800);
  assert.deepEqual(band, { lo: 67, hi: 792 });
  const at = placePopover(r, 520, band, 520);
  assert.deepEqual(at, { top: 67, maxHeight: 467 });
  assert.ok(at.top >= header.bottom, "under the header");
  // room below: below, at full height
  assert.deepEqual(placePopover({ top: 100, bottom: 132 }, 520, popoverBand({ top: 100, bottom: 132 }, [header], 900), 520), { top: 138, maxHeight: 520 });
  // no room below, room above: above, at full height
  assert.deepEqual(placePopover({ top: 700, bottom: 732 }, 520, popoverBand({ top: 700, bottom: 732 }, [header], 900), 520), { top: 174, maxHeight: 520 });
  // a region below the button (the import dialog's footer) bounds the band's bottom
  assert.deepEqual(popoverBand({ top: 300, bottom: 332 }, [{ top: 700, bottom: 740 }], 800), { lo: 8, hi: 692 });
  // without regions: the window less the margin (as before)
  assert.deepEqual(popoverBand(r, [], 800), { lo: 8, hi: 792 });
  // short content: its own height, the cap unchanged
  assert.deepEqual(placePopover(r, 200, band, 520), { top: 578, maxHeight: 214 });
});

// ================================================================================================ 2. original icons
test("object-fit: contain and object-position: center only on the item images of keycaps and item names (not svgs, not picker rows)", () => {
  const dir = "src/features/keyboard-mapping/styles";
  const decls: string[] = [];
  for (const f of fs.readdirSync(new URL(`../${dir}`, import.meta.url)).filter((x) => x.endsWith(".css"))) {
    const css = read(`${dir}/${f}`).replace(/\/\*[\s\S]*?\*\//g, "");
    for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      for (const d of m[2].split(";").map((x) => x.trim()).filter((x) => /^object-(?:fit|position)\s*:/.test(x))) decls.push(`${m[1].trim()} => ${d}`);
    }
  }
  assert.deepEqual(decls.filter((d) => !d.startsWith(".km-shot ")), [            // (.km-shot: the wizard's example pictures, unchanged)
    ".km-key__icon > img, .km-iname__icon > img => object-fit: contain",
    ".km-key__icon > img, .km-iname__icon > img => object-position: center",
  ]);
  assert.ok(!decls.some((d) => /km-picker|svg(?!\.km-shot__demo)/.test(d)), "never on the picker's rows or on glyphs (svg)");
  // the slots are the ones that hold an item's ItemIcon (an <img> when the catalog carries art, else a glyph svg)
  assert.match(read("src/features/keyboard-mapping/components/icons.tsx"), /<img src=\{s\.art\} width=\{size\} height=\{size\} alt=\{item\.name\} draggable=\{false\} \/>/);
  assert.match(read("src/features/keyboard-mapping/components/KeyboardBoard.tsx"), /<span className="km-key__icon">\{art \? <ItemIcon item=\{[^}]*\}\} size=\{24\} \/>/);
  assert.match(read("src/features/keyboard-mapping/components/itemParts.tsx"), /<span className="km-iname__icon"[^>]*>\s*<ItemIcon/);
  // the slot sizes are unchanged
  const page = read(`${dir}/keyboardMapping.page.css`);
  assert.match(page, /\.km-iname__icon \{ display: flex; flex: none; width: 20px; height: 20px;/);
});

// ================================================================================================ 3. the picker
test("picker: the search field takes the focus once the picker is shown (not while hidden)", async () => {
  const src = read("src/features/keyboard-mapping/components/ItemPicker.tsx");
  const place = src.slice(src.indexOf("useLayoutEffect(() => {\n    const el = ref.current;"), src.indexOf("}, [anchorSel]);"));
  assert.ok(place.length > 100);
  assert.doesNotMatch(place, /search\.current\?\.focus\(\)/, "the placement no longer focuses the field (it is still hidden there)");
  assert.match(place, /return \(\) => \{ if \(anchor && document\.contains\(anchor\)\) anchor\.focus\(\); \};/);   // the focus goes back on close, as before
  assert.match(src, /const shown = pos !== null;\n\s*useLayoutEffect\(\(\) => \{ if \(shown\) search\.current\?\.focus\(\); \}, \[shown\]\);/);
  // shown = placed: the hidden style is used only until then
  assert.match(src, /style=\{pos \?\? \{ left: 0, top: 0, visibility: "hidden" \}\}/);
});

test("picker: the category row under the search field (All, Skills, Potions, Buffs, Functions), the module's chips, All pressed", async () => {
  assert.deepEqual(C.PICKER_CATEGORIES.map((c) => [c.key, c.label]),
    [["all", "All"], ["skill", "Skills"], ["potion", "Potions"], ["buff", "Buffs"], ["function", "Functions"]]);
  const c = await cases();
  for (const k of ["picker", "picker in import"]) {
    const h = dec(c[k]);
    const head = h.slice(h.indexOf('class="km-picker__head"'), h.indexOf('class="km-picker__groups"'));
    assert.ok(head.indexOf('aria-label="Search items by name"') < head.indexOf('class="km-picker__cats"'), `${k}: under the search field`);
    const row = head.match(/<div class="km-picker__cats" role="group" aria-label="Item category">(.*?)<\/div>/)?.[1] ?? "";
    assert.deepEqual([...row.matchAll(/<button type="button" class="km-chip" aria-pressed="(true|false)">([^<]*)<\/button>/g)].map((m) => [m[2], m[1]]),
      [["All", "true"], ["Skills", "false"], ["Potions", "false"], ["Buffs", "false"], ["Functions", "false"]], k);
  }
  // the picker state in the store is unchanged (the category is the open picker's own)
  const s = P.keysReducer(P.initialKeysState(M.MOCK_PAGE, M.MOCK_SAVED, M.MOCK_RECEIVED), { type: "picker/open", target: "draft", code: "KeyA" });
  assert.deepEqual(s.picker, { target: "draft", code: "KeyA", query: "" });
  // the chip style: the module's filter chip with its purple pressed state
  const comp = read("src/features/keyboard-mapping/styles/keyboardMapping.components.css");
  assert.match(comp, /\.km-chip\[aria-pressed="true"\]/);
});

test("category filter: from each entry's kind, combined with the search; All is today's list; unknown kinds, retired and other-client entries as before", () => {
  const all = C.searchItems(cat, "");
  assert.deepEqual(C.searchItems(cat, "", "cosmic", "all"), all);                   // All = today's list
  for (const q of ["", "potion", "o", "skills"]) assert.deepEqual(C.searchItems(cat, q, "cosmic", "all"), C.searchItems(cat, q));
  const kindOf = new Map(cat.items.map((x) => [x.id, x.kind]));
  for (const k of ["skill", "potion", "buff", "function"] as const) {
    const g = C.searchItems(cat, "", "cosmic", k);
    assert.ok(ids(g).length > 0, k);
    assert.ok(ids(g).every((id) => kindOf.get(id) === k), `${k}: only that kind`);
    // every entry of that kind that All offers, in the same groups and order
    assert.deepEqual(ids(g), ids(all).filter((id) => kindOf.get(id) === k), k);
    assert.deepEqual(g.map((x) => x.key), all.filter((x) => x.items.some((i) => kindOf.get(i.id) === k)).map((x) => x.key), k);
  }
  assert.deepEqual(ids(C.searchItems(cat, "", "cosmic", "skill")), ["lucky_seven", "dark_sight", "other_skill"]);
  assert.deepEqual(ids(C.searchItems(cat, "", "cosmic", "buff")), ["haste", "claw_booster", "other_buff", "power_guard"]);
  assert.deepEqual(C.searchItems(cat, "", "cosmic", "buff").map((g) => g.key), ["buff", "other", "other-client"]);
  // an entry of kind "other" is under All only
  assert.ok(ids(all).includes("elixir"));
  for (const k of ["skill", "potion", "buff", "function"] as const) assert.ok(!ids(C.searchItems(cat, "", "cosmic", k)).includes("elixir"), k);
  // retired: never (any category)
  for (const k of C.PICKER_CATEGORIES) assert.ok(!ids(C.searchItems(cat, "", "cosmic", k.key)).includes("double_stab"), k.key);
  // search and category combine
  assert.deepEqual(ids(C.searchItems(cat, "red", "cosmic", "potion")), ["red_potion"]);
  assert.deepEqual(ids(C.searchItems(cat, "elixir", "cosmic", "potion")), ["mana_elixir"]);              // not the "other" Elixir
  assert.deepEqual(ids(C.searchItems(cat, "elixir")), ["mana_elixir", "elixir"]);
  // a group title, as today: the whole Potions group (the "Other" group's Other potion only by its own name)
  assert.deepEqual(ids(C.searchItems(cat, "potions", "cosmic", "potion")), ["red_potion", "orange_potion", "white_potion", "blue_potion", "mana_elixir"]);
  assert.deepEqual(ids(C.searchItems(cat, "potions", "cosmic", "potion")), ids(C.searchItems(cat, "potions")));
  assert.deepEqual(C.searchItems(cat, "haste", "cosmic", "skill"), []);
  assert.deepEqual(ids(C.searchItems(cat, "guard", "cosmic", "buff")), ["power_guard"]);
  // the kind, never the id or the name: an entry named and keyed like a potion but of kind skill is a skill
  const odd = { ...cat, items: [...cat.items, { ...cat.items.find((x) => x.id === "lucky_seven")!, n: 99, id: "potion_like", name: "Potion-like skill" }] };
  assert.ok(ids(C.searchItems(odd, "", "cosmic", "skill")).includes("potion_like"));
  assert.ok(!ids(C.searchItems(odd, "", "cosmic", "potion")).includes("potion_like"));
  // the other client: its entries stay in "Other client" under their kind
  assert.deepEqual(ids(C.searchItems(cat, "", "classic", "buff")), ["power_guard", "haste", "claw_booster", "other_buff"]);
  // the code: the kind filter is the only change to the offered entries
  const src = read("src/features/keyboard-mapping/state/itemCatalog.ts");
  assert.match(src, /const offered = c\.items\.filter\(\(x\) => !x\.retired && \(category === "all" \|\| x\.kind === category\)\);/);
});

// ================================================================================================ 3c / 4. tooltips
test("an assigned key's tooltip names its item in full (keycap data-ds-tip, from the key's view)", async () => {
  const P0 = P.initialKeysState(M.MOCK_PAGE, M.MOCK_SAVED, M.MOCK_RECEIVED);
  const views = K.keyViews(P0.draft, P0.draft, M.MOCK_PAGE.rules, M.MOCK_RECEIVED.catalog, K.checkDraft(P0.draft, M.MOCK_PAGE.rules, M.MOCK_RECEIVED.catalog));
  const names = new Map(M.MOCK_RECEIVED.catalog.items.map((x) => [x.id, x.name]));
  let n = 0;
  for (const [code, id] of Object.entries(P0.draft.items)) {
    const v = views.get(code);
    if (!v || !id) continue;
    assert.ok(v.tip.includes(names.get(id)!), `${code}: ${v.tip}`);
    n++;
  }
  assert.ok(n >= 8, `${n} assigned keys`);
  const c = await cases();
  const b = dec(c["board"]);
  for (const name of ["Haste", "Lucky Seven", "Red Potion", "Item inventory", "Dark Sight"]) {
    assert.ok([...b.matchAll(/data-ds-tip="([^"]*)"/g)].some((m) => m[1].includes(name)), name);
  }
});

test("nav: an expanded label that fits has no tooltip; one the sidebar cuts short (measured) shows the whole label; collapsed and own tips unchanged", async () => {
  const c = await cases();
  const tipOf = (h: string) => dec(h).match(/data-ds-tip="([^"]*)"/)?.[1] ?? null;
  assert.equal(tipOf(c["nav, expanded"]), null);
  assert.equal(tipOf(c["nav, collapsed"]), "Keyboard Mapping");
  assert.equal(tipOf(c["nav, own tip"]), "Opens the keys");
  assert.match(dec(c["nav, own tip"]), /aria-describedby=/);
  const src = read("src/components/ui/nav-item.tsx");
  assert.match(src, /const text = tip !== undefined \? tip : collapsed \|\| cut \? label : null;/);
  assert.match(src, /setCut\(el\.scrollWidth > el\.clientWidth\)/);
  assert.match(src, /<span ref=\{labelRef\} className="ds-nav-item__label">\{label\}<\/span>/);
  // a tip equal to the label is the tooltip only (no description), as for the collapsed item
  assert.match(src, /const describe = !!text && text !== label;/);
});

test("shell: the header's horizontal padding is the content's (20 px, 12 px up to 1099 px); the account email keeps its full-text title", () => {
  const css = read("src/styles/appShell.css").replace(/\/\*[\s\S]*?\*\//g, "");
  const tail = css.slice(css.lastIndexOf(".app-shell__main.km-ambient-host"));
  assert.match(tail, /\.app-shell__header \{\s*padding-left: 20px;\s*padding-right: 20px;\s*\}/);
  assert.match(tail, /@media \(max-width: 1099px\) \{\s*\.app-shell__header \{\s*padding-left: 12px;\s*padding-right: 12px;\s*\}\s*\}/);
  const app = read("src/App.tsx");
  assert.match(app, /px-3 pb-3 min-\[1100px\]:px-5 min-\[1100px\]:pb-5/);       // the content's padding (12 / 20 px)
  assert.match(app, /size\.w < 1100 \? "compact" : "full"/);                         // Full from 1100 px, as the media query
  assert.match(read("src/screens/account/index.tsx"), /title=\{a\.email \?\? undefined\}/);
});
