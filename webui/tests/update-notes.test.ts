/* The update card's release notes (UP-2): the restricted plain-text convention (src/screens/update/notes.ts), the
   literal-text guarantee (U-3) on the rendered card, the size on the card (U-1) and the screen's guards (no HTML
   injection API, no package beyond the ones the page already uses). Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { headingOf, parseNotes, SECTION_TITLE } from "../src/screens/update/notes.ts";

const WEBUI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SCREEN = "src/screens/update";
const walk = (rel: string): string[] => fs.readdirSync(path.join(WEBUI, rel), { withFileTypes: true })
  .flatMap((e) => (e.isDirectory() ? walk(`${rel}/${e.name}`) : [`${rel}/${e.name}`]));

/** A reference notes file in the convention (every list marker, a heading with a colon, a closing paragraph). */
const REFERENCE = [
  "This release brings the new Dashboard.",
  "",
  "New Features",
  "- Full and Mini Dashboard with live HP, MP and EXP.",
  "- Session statistics: EXP per hour and levels gained,",
  "  counted from the game's own status bar.",
  "",
  "Improvements:",
  "* Faster start-up on older computers.",
  "• The update card shows the exact download size.",
  "",
  "Bug Fixes",
  "- The overlay no longer flickers when the window moves.",
  "",
  "Thanks for testing!",
].join("\n");

test("headingOf: exactly the three headings, any case, an optional colon", () => {
  for (const [line, id] of [["New Features", "features"], ["new features", "features"], ["NEW FEATURES:", "features"],
    ["  Improvements :  ", "improvements"], ["Bug Fixes", "fixes"], ["bug fixes:", "fixes"]] as const) {
    assert.equal(headingOf(line), id, line);
  }
  for (const line of ["## New Features", "New  Features", "New Features!", "Features", "Bug fixes and more", "- Bug Fixes",
    "Improvements: faster", "**Improvements**", ""]) assert.equal(headingOf(line), null, line);
});

test("U-2: the reference notes become the three sections in authored order; other text verbatim", () => {
  const p = parseNotes(REFERENCE);
  assert.equal(p.kind, "sections");
  if (p.kind !== "sections") return;
  assert.deepEqual(p.intro, [{ kind: "text", text: "This release brings the new Dashboard." }]);
  assert.deepEqual(p.sections.map((s) => [s.id, s.title]), [
    ["features", "New Features"], ["improvements", "Improvements"], ["fixes", "Bug Fixes"]]);
  assert.deepEqual(p.sections[0].blocks, [{ kind: "list", items: [
    "Full and Mini Dashboard with live HP, MP and EXP.",
    "Session statistics: EXP per hour and levels gained, counted from the game's own status bar."] }]);
  assert.deepEqual(p.sections[1].blocks, [{ kind: "list", items: [
    "Faster start-up on older computers.", "The update card shows the exact download size."] }]);
  assert.deepEqual(p.sections[2].blocks, [
    { kind: "list", items: ["The overlay no longer flickers when the window moves."] },
    { kind: "text", text: "Thanks for testing!" }]);
  // the authored order is kept, and a repeated heading is a section of its own
  const order = parseNotes("Bug Fixes\n- one\nNew Features\n- two\nBug Fixes\n- three");
  assert.ok(order.kind === "sections");
  if (order.kind === "sections") assert.deepEqual(order.sections.map((s) => s.id), ["fixes", "features", "fixes"]);
});

test("U-2: paragraphs and anything outside the convention stay verbatim", () => {
  const p = parseNotes("Intro line one\n   indented, kept as written\n\nNew Features\n-no space is text\n*also text\n" +
    "## Markdown is text\n**bold** is text\n- item\nnot indented: a new paragraph\n\n  indented after a blank line: text");
  assert.ok(p.kind === "sections");
  if (p.kind !== "sections") return;
  assert.deepEqual(p.intro, [{ kind: "text", text: "Intro line one\n   indented, kept as written" }]);
  assert.deepEqual(p.sections[0].blocks, [
    { kind: "text", text: "-no space is text\n*also text\n## Markdown is text\n**bold** is text" },
    { kind: "list", items: ["item"] },
    { kind: "text", text: "not indented: a new paragraph" },
    { kind: "text", text: "  indented after a blank line: text" },
  ]);
  // an empty heading, CRLF line ends, an empty item ("- ") is text
  const q = parseNotes("Improvements\r\n\r\nBug Fixes\r\n- \r\n- real");
  assert.ok(q.kind === "sections");
  if (q.kind === "sections") {
    assert.deepEqual(q.sections[0].blocks, []);
    assert.deepEqual(q.sections[1].blocks, [{ kind: "text", text: "- " }, { kind: "list", items: ["real"] }]);
  }
});

test("the authoring example in release_build/PUBLISHING.md gives the three sections", () => {
  const doc = fs.readFileSync(path.join(WEBUI, "../release_build/PUBLISHING.md"), "utf8");
  const example = /```text\r?\n([\s\S]*?)```/.exec(doc)?.[1];
  assert.ok(example, "PUBLISHING.md has the example notes");
  const p = parseNotes(example);
  assert.ok(p.kind === "sections");
  if (p.kind !== "sections") return;
  assert.deepEqual(p.sections.map((x) => x.id), ["features", "improvements", "fixes"]);
  assert.equal(p.intro.length, 1);
  assert.ok(p.sections.every((x) => x.blocks.length === 1 && x.blocks[0].kind === "list"));
});

test("no recognised heading: one plain block, as before; nothing: no release notes", () => {
  assert.deepEqual(parseNotes("What's new:\n- faster\n\n<b>x</b>  "), { kind: "plain", text: "What's new:\n- faster\n\n<b>x</b>" });
  for (const x of [null, undefined, "", "  \n \r\n "]) assert.deepEqual(parseNotes(x), { kind: "empty" });
  assert.deepEqual(Object.values(SECTION_TITLE), ["New Features", "Improvements", "Bug Fixes"]);
});

test("the parser is linear on the largest notes (20,000 characters)", () => {
  const big = ("New Features\n" + "- x\n  y\n".repeat(2000)).slice(0, 20000);
  const t = Date.now();
  const p = parseNotes(big);
  assert.ok(Date.now() - t < 500);
  assert.ok(p.kind === "sections" && p.sections[0].blocks.length === 1);
});

// ------------------------------------------------------------------------------------------------ rendered (U-1, U-3)
const render = async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  return (await renderCases(undefined, "../update/cases.tsx")) as Record<string, string>;
};

test("U-3: HTML, script and javascript: in the notes render as literal text (no element, no link, no handler)", async () => {
  const c = await render();
  for (const k of ["notes hostile", "notes hostile plain", "card offer", "card failed signature"]) {
    const h = c[k];
    assert.ok(h, k);
    // the only elements are the card's own (no element from the notes)
    const tags = new Set([...h.matchAll(/<([a-zA-Z][\w-]*)/g)].map((m) => m[1].toLowerCase()));
    for (const t of tags) assert.ok(["div", "section", "h2", "h3", "h4", "p", "ul", "li", "span", "svg", "path", "circle",
      "line", "polyline", "rect", "button"].includes(t), `${k}: unexpected element <${t}>`);
    assert.doesNotMatch(h, /<(?:script|img|iframe|a|b|i)[\s>]/i, k);
    // attributes of the real tags (the text never holds a bare "<": the notes' own "<" is escaped)
    for (const [tag] of h.matchAll(/<[a-zA-Z][^>]*>/g)) {
      assert.doesNotMatch(tag, /\son[a-z]+=/i, `${k}: no event handler attribute: ${tag}`);
      assert.doesNotMatch(tag, /\s(?:href|src|srcdoc|formaction)=/i, `${k}: no link or source attribute: ${tag}`);
      assert.doesNotMatch(tag, /javascript:/i, `${k}: no javascript: in an attribute: ${tag}`);
    }
  }
  // the text is there, escaped
  assert.match(c["notes hostile"], /&lt;script&gt;alert\(2\)&lt;\/script&gt;/);
  assert.match(c["notes hostile"], /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(c["notes hostile"], /javascript:alert\(4\)/);
  assert.match(c["notes hostile"], /&amp;amp; &amp;lt;b&amp;gt;/);                   // entities are not decoded either
  assert.match(c["notes hostile plain"], /&lt;script&gt;alert\(6\)&lt;\/script&gt;/);
  assert.match(c["card failed signature"], /&lt;script&gt;alert\(8\)&lt;\/script&gt;/);
  // the sections carry their words and an icon, never colour alone
  for (const t of ["New Features", "Bug Fixes"]) assert.match(c["notes hostile"], new RegExp(`<svg[^>]*>.*?</svg>${t}</h4>`));
});

test("U-1: the card shows the signed size exactly; only the download has a percentage", async () => {
  const c = await render();
  assert.match(c["card offer"], /Download size<\/span><span[^>]*>231\.4 MB \(231,412,345 bytes\)</);
  assert.match(c["card offer"], />Install\.\.\.</);
  assert.match(c["card downloading"], /aria-valuenow="37"/);
  assert.match(c["card downloading"], /Downloaded 37 % of 231\.4 MB\./);
  assert.doesNotMatch(c["card verifying"], /progressbar|\d+ %/);                      // a named step, no invented number
  assert.match(c["card verifying"], /aria-current="step"[^>]*>.*?Check</);
  // the size row belongs to the offer only: never on a failure (even with a size in the payload), the steps or ready
  for (const k of ["card failed signature", "card downloading", "card verifying", "card ready", "card ready relaunch"]) {
    assert.doesNotMatch(c[k], /up-size|Download size|231,412,345/, k);
  }
});

test("the steps: a restart in progress only when the app restarts itself; relaunch failed = the user starts it", async () => {
  const c = await render();
  assert.match(c["card ready"], /aria-current="step"[^>]*>.*?Restart<\/span><span class="ds-sr-only"> \(in progress\)/);
  const r = c["card ready relaunch"];
  assert.doesNotMatch(r, /aria-current|in progress|up-spin/);                         // nothing is under way
  assert.doesNotMatch(r, />Restart</);
  assert.match(r, /data-state="todo"[^>]*>.*?Start again<\/span><span class="ds-sr-only"> \(next\)/);
  assert.equal((r.match(/data-state="done"/g) ?? []).length, 3);                      // download, check, install
  assert.match(r, />Close now</);
});

test("preview isolation: the production build is index.html only; nothing outside preview/ imports it", () => {
  const prod = fs.readFileSync(path.join(WEBUI, "vite.config.ts"), "utf8");
  assert.doesNotMatch(prod, /rollupOptions|input|preview/);                         // Vite's default entry: index.html
  assert.match(fs.readFileSync(path.join(WEBUI, "index.html"), "utf8"), /<script type="module" src="\/src\/main\.tsx"><\/script>/);
  const inPreview = (f: string) => f.startsWith(`${SCREEN}/preview/`);
  for (const f of walk("src").filter((x) => /\.(tsx?|css)$/.test(x) && !inPreview(x))) {
    assert.doesNotMatch(fs.readFileSync(path.join(WEBUI, f), "utf8"), /from\s+["'][^"']*\/preview\/|import\s+["'][^"']*\/preview\//, f);
  }
  for (const f of ["index.html", "src/main.tsx", "src/App.tsx"]) {
    assert.doesNotMatch(fs.readFileSync(path.join(WEBUI, f), "utf8"), /update-preview|screens\/update\/preview/, f);
  }
  // the preview's Vite config names no output folder and empties nothing (a check build gives every option inline)
  const cfg = fs.readFileSync(path.join(WEBUI, "vite.update-preview.config.ts"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  assert.doesNotMatch(cfg, /build\s*:|outDir|emptyOutDir/);
  assert.match(cfg, /host: "127\.0\.0\.1"/);
});

test("guards: no HTML injection API in the update screen; it imports only what the page already uses", () => {
  const files = walk(SCREEN).filter((f) => /\.(tsx?|css)$/.test(f));
  assert.ok(files.includes(`${SCREEN}/notes-view.tsx`) && files.includes(`${SCREEN}/view.tsx`));
  const bad = /dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|DOMParser|createContextualFragment|document\.write|\beval\(|new Function/;
  const code = (t: string) => t.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/[^\n]*/g, "$1");   // comments may name them
  for (const f of files) assert.doesNotMatch(code(fs.readFileSync(path.join(WEBUI, f), "utf8")), bad, f);
  const allowed = /^(?:react|react-dom\/client|lucide-react|@\/components\/ui\/[a-z-]+|@\/components\/PromptHost|@\/bridge\/[a-z]+|@\/lib\/utils|\.{1,2}\/[\w./-]+)$/;
  for (const f of files.filter((x) => /\.tsx?$/.test(x))) {
    for (const m of fs.readFileSync(path.join(WEBUI, f), "utf8").matchAll(/^\s*import\s+(?:[^"';]*?\s+from\s+)?["']([^"']+)["']/gm)) {
      assert.match(m[1], allowed, `${f} imports ${m[1]}`);
    }
  }
});
