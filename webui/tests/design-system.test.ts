/* Design system DS1 guards (src/design-system, src/components/ui, the Keyboard Mapping module, the onboarding wizard
   src/screens/onboarding: the first production screen built on DS1, release 0.1.3 W2, K-9; and the update card
   src/screens/update, 0.1.4 update page). Run: npm test.
   (a) literal guard: no colour, gradient, shadow, radius, font-size, duration or z-index literal outside tokens.css,
       apart from the short allowlist below (a reason per entry; an unused entry fails);
   (b) scoping: tokens.css declares only --ds-*, every --ds-* in use is declared, the rules are scoped to .ds-* / .sc-*
       / .km-*, the stylesheets are imported only where allowed and no production file references the design system;
   (c) legacy identity: outside a DsScope the components of src/components/ui render exactly the base markup
       (tests/design-system/legacy-golden.json, made from 97cd38c by tests/design-system/make-golden.mjs);
   plus the measured design rules: 10px only at the four documented places, 11px minimum, the documented breakpoints,
   U3 stale grey, U4 combat coral distinct from red, disabled contrast >= 4.5:1, no opacity on disabled states, one
   focus ring. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEBUI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string): string => fs.readFileSync(path.join(WEBUI, rel), "utf8");
const walk = (rel: string): string[] => fs.readdirSync(path.join(WEBUI, rel), { withFileTypes: true })
  .flatMap((e) => (e.isDirectory() ? walk(`${rel}/${e.name}`) : [`${rel}/${e.name}`]));
const lineOf = (text: string, index: number): number => text.slice(0, index).split("\n").length;

const TOKENS = "src/design-system/tokens.css";
const DS_CSS = ["src/design-system/base.css", "src/design-system/components.css"];
const SHOWCASE_CSS = ["src/design-system/showcase/showcase.css"];
const MODULE = "src/features/keyboard-mapping";
const MODULE_CSS = walk(`${MODULE}/styles`).filter((f) => f.endsWith(".css"));
const PREVIEW_CSS = [`${MODULE}/preview/preview.css`];       // the preview page's own shell (dev only)
const ONBOARDING = "src/screens/onboarding";                  // the setup wizard (0.1.3 W2): DS1 only, mounted in production
const ONBOARDING_CSS = walk(ONBOARDING).filter((f) => f.endsWith(".css"));
const UPDATE = "src/screens/update";                          // the update card (0.1.4 update page): DS1 only, mounted in production
const UPDATE_CSS = walk(UPDATE).filter((f) => f.endsWith(".css"));
// the production app shell (owner specification 2026-12-09): its own elements styled with the :root tokens
const APP_SHELL = "src/App.tsx";
const APP_SHELL_CSS = ["src/styles/appShell.css"];
// the production Desktop / Compact and Mini Dashboard (owner specification 2026-12-09): design-system screens with their
// own scoped stylesheet (the owner's accent variables are its only literals, allowlisted below)
const DASHBOARD = ["src/screens/dashboard.tsx", "src/screens/mini.tsx"];
const DASHBOARD_CSS = ["src/screens/dashboard/dashboard.css"];
// the Farming page (0.1.6 Farming UI, owner specification FARMING_UI_SPEC_2026-12-13.md): a design-system screen in its own
// DsScope with its own scoped stylesheet (guarded like the Dashboard's; the owner's values are its only literals, declared
// once as --farm-* variables on .farming-page, see FARMING_OWNER below). Its script is NOT in the script literal guard: it keeps the
// legacy text classes the Farming tests pin (tests/farming-combat-skill.test.ts, keyboard-mapping-wiring.test.ts: the
// warning lines and the attack key note) and the development-only Farming area's legacy markup
const FARMING = ["src/screens/farming.tsx"];
const FARMING_CSS = ["src/screens/farming/farming.css"];
// the Alerts page (v0.1.7 notification preferences; owner 2026-12-13: keep the purple / pink design system, no redesign
// of the Alerts page): a legacy screen whose notification switches alone render in ONE switch-only DsScope (checked
// below); nothing else of the page names the design system
const ALERTS = "src/screens/alerts.tsx";
// the Patrol area editor (v0.1.7 Restricted Patrol Area step 3): a design-system dialog of the Farming page, portalled to
// <body> in its own DsScope with its own scoped stylesheet; guarded like the onboarding wizard (CSS and scripts)
const PATROL = "src/screens/patrol-area";
const PATROL_CSS = walk(PATROL).filter((f) => f.endsWith(".css"));
// the Session History screen (0.1.7, owner 2026-12-14): a design-system screen in its own DsScope with the Dashboard's
// stylesheet and its own scoped one; guarded like the Dashboard (CSS and scripts)
const HISTORY = "src/screens/history";
const HISTORY_SCREEN = `${HISTORY}/HistoryScreen.tsx`;
const HISTORY_CSS = walk(HISTORY).filter((f) => f.endsWith(".css"));
const GUARDED_CSS = [...DS_CSS, ...SHOWCASE_CSS, ...MODULE_CSS, ...PREVIEW_CSS, ...ONBOARDING_CSS, ...UPDATE_CSS, ...APP_SHELL_CSS, ...DASHBOARD_CSS,
  ...FARMING_CSS, ...PATROL_CSS, ...HISTORY_CSS];
const SCRIPT = /\.tsx?$/;
const GUARDED_TS = [...walk("src/components/ui"), ...walk("src/design-system"), ...walk(MODULE), ...walk(ONBOARDING), ...walk(UPDATE), ...DASHBOARD,
  ...walk(PATROL), ...walk(HISTORY)].filter((f) => SCRIPT.test(f));

// ------------------------------------------------------------------------------------------------ a small CSS reader
interface Decl { prop: string; value: string; line: number }
interface Block { prelude: string; at: string[]; line: number; decls: Decl[] }

function blanked(text: string): string {          // comments to spaces (line numbers kept)
  return text.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "));
}
function parseCss(rel: string, source?: string): Block[] {
  const t = blanked(source ?? read(rel));
  const out: Block[] = [];
  const stack: Block[] = [];
  let buf = "", bufAt = 0, quote = "";
  const flushDecl = () => {
    const s = buf.trim();
    const top = stack[stack.length - 1];
    if (s && top) {
      const i = s.indexOf(":");
      assert.ok(i > 0, `${rel}:${lineOf(t, bufAt)}: cannot read "${s.slice(0, 60)}"`);
      top.decls.push({ prop: s.slice(0, i).trim(), value: s.slice(i + 1).trim().replace(/\s+/g, " "), line: lineOf(t, bufAt + buf.indexOf(s)) });
    }
    buf = "";
  };
  for (let i = 0; i < t.length; i++) {
    const c = t[i];
    if (quote) { buf += c; if (c === quote) quote = ""; continue; }
    if (c === '"' || c === "'") { if (!buf) bufAt = i; buf += c; quote = c; continue; }
    if (c === "{") {
      const b: Block = { prelude: buf.trim().replace(/\s+/g, " "), at: stack.map((x) => x.prelude).filter((p) => p.startsWith("@")), line: lineOf(t, bufAt + buf.indexOf(buf.trim())), decls: [] };
      stack.push(b); out.push(b); buf = "";
    } else if (c === "}") { flushDecl(); stack.pop(); }
    else if (c === ";") flushDecl();
    else { if (!buf) bufAt = i; buf += c; }
  }
  assert.equal(stack.length, 0, `${rel}: unbalanced braces`);
  return out;
}
const selectors = (prelude: string): string[] => prelude.split(/,(?![^(]*\))/).map((s) => s.trim()).filter(Boolean);
const isRule = (b: Block) => !b.prelude.startsWith("@") && !b.at.some((a) => a.startsWith("@keyframes"));

// ------------------------------------------------------------------------------------------------ colour helpers
const hexRgb = (h: string): number[] => {
  const x = h.replace("#", "");
  const f = x.length === 3 ? [...x].map((c) => c + c).join("") : x.slice(0, 6);
  return [0, 2, 4].map((i) => parseInt(f.slice(i, i + 2), 16));
};
const lin = (c: number) => { const s = c / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
const luminance = (h: string) => { const [r, g, b] = hexRgb(h).map(lin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
/** WCAG 2 contrast ratio */
const contrast = (a: string, b: string) => { const x = luminance(a), y = luminance(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
/** OKLab (Ottosson 2020) */
const oklab = (h: string): number[] => {
  const [r, g, b] = hexRgb(h).map(lin);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
};
const deltaE = (a: string, b: string) => { const x = oklab(a), y = oklab(b); return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]); };
const chroma = (h: string) => { const [, a, b] = oklab(h); return Math.hypot(a, b); };

const tokenBlocks = parseCss(TOKENS);
const ROOT: Record<string, string> = Object.fromEntries(tokenBlocks.filter((b) => b.prelude === ":root" && b.at.length === 0)
  .flatMap((b) => b.decls.map((d) => [d.prop, d.value])));
const hexToken = (name: string): string => {
  const v = ROOT[name];
  assert.ok(v && /^#[0-9A-Fa-f]{6}$/.test(v), `${name} is a 6-digit hex colour in tokens.css (got ${v})`);
  return v;
};

// ================================================================================================ (a) literal guard
const LEGACY_REASON = "legacy (non-DS) markup of a production component: unchanged from base 97cd38c and pinned byte-identical by the legacy golden (test c)";
interface Allow { file: string; kind: string; text?: string; reason: string }
const ALLOW: Allow[] = [
  { file: `${MODULE}/components/icons.tsx`, kind: "hex",
    reason: "original illustration art (SVG gradient stops and fills of the potion, star, flame, shield and skill pictograms): drawing colours of a picture, not UI tokens; original art (the flask was redrawn larger in the 2026-12-09 visual polish)" },
  { file: "src/components/ui/product-mark.tsx", kind: "hex",
    reason: "the product mark's original vector art (gradient stops and the glyph fill): drawing colours of a picture, moved unchanged from the module's icons.tsx for the app shell (2026-12-09)" },
  { file: "src/components/ui/*", kind: "tailwind",
    reason: `${LEGACY_REASON}. Accepted only for a class that the legacy golden markup itself contains` },
  { file: "src/components/ui/button.tsx", kind: "rgb", text: "rgba(255,255,255,0.15)", reason: `${LEGACY_REASON} (inside the arbitrary shadow class of the legacy success variant)` },
];

// the stylesheets' allowlist (checked by the CSS test, an unused entry fails there)
const OWNER_ACCENTS = "the owner's Dashboard accent variables, declared exactly as given in the owner's specification (DASHBOARD_IMPLEMENTATION_SPEC.md section B.4, 2026-12-09) on the two Dashboard scopes only; they colour the KPI values and the HP / MP / EXP bars";
const CSS_ALLOW: Allow[] = [
  ["--dashboard-exp-accent", "#b779ff"], ["--dashboard-rate-accent", "#56baff"], ["--dashboard-levels-accent", "#ffd166"],
  ["--dashboard-duration-accent", "#52dfa3"], ["--dashboard-hp-accent", "#ef476f"], ["--dashboard-mp-accent", "#3498ff"],
  ["--dashboard-exp-bar-accent", "#a855f7"],
].map(([prop, value]) => ({ file: DASHBOARD_CSS[0], kind: "hex", text: `${prop}: ${value}`, reason: OWNER_ACCENTS } as Allow)).concat([
  { file: DASHBOARD_CSS[0], kind: "font-size", text: "font-size: 30px",
    reason: "the owner's Desktop KPI figure (final visual polish, 2026-12-09: 26 -> ~30 px, 'a scoped value is allowed; no new global token'): .dashboard-kpi__value on the full layout only; Compact and narrow keep the scale's 26 / 20 px" },
]);

interface Finding { file: string; line: number; kind: string; text: string }

// the Farming page's owner values (FARMING_UI_SPEC_2026-12-13.md sections 5, 6, 9, 10, 11, 13, 14; the owner: "Do not
// reinterpret values"): literals are accepted ONLY as the --farm-* declarations of the one .farming-page block, and a
// shadow / radius / font-size of that stylesheet only as a single var(--farm-*) reference to them
const FARMING_OWNER = "the owner's Farming page values, declared verbatim from the owner's specification once as --farm-* variables on .farming-page; the page's rules use them only through var(--farm-*)";
const farmingOwnerBlocks = () => parseCss(FARMING_CSS[0]).filter((b) => b.decls.some((d) => d.prop.startsWith("--farm-")));
function farmingOwner(f: Finding): boolean {
  if (f.file !== FARMING_CSS[0]) return false;
  const lines = new Set(farmingOwnerBlocks().filter((b) => b.prelude === ".farming-page" && b.at.length === 0)
    .flatMap((b) => b.decls.filter((d) => d.prop.startsWith("--farm-")).map((d) => d.line)));
  if (lines.has(f.line) && f.text.startsWith("--farm-")) return true;
  return ["shadow", "radius", "font-size"].includes(f.kind) && /^[a-z-]+: var\(--farm-[a-z0-9-]+\)$/.test(f.text);
}

function cssFindings(rel: string, source?: string): Finding[] {
  const out: Finding[] = [];
  const add = (d: Decl, kind: string, text: string) => out.push({ file: rel, line: d.line, kind, text: `${d.prop}: ${text}` });
  for (const b of parseCss(rel, source)) for (const d of b.decls) {
    const v = d.value;
    const bare = v.replace(/var\([^()]*\)/g, "").replace(/"[^"]*"|'[^']*'/g, "");
    if (/#[0-9a-fA-F]{3,8}\b/.test(v)) add(d, "hex", v);
    if (/\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(\s*[\d.]/.test(v)) add(d, "rgb", v);     // rgba(var(--ds-x-rgb), a) is the token tint form
    if (/\b(?:white|black|red|green|blue|yellow|orange|purple|gray|grey|pink|cyan|magenta|silver|gold|navy|teal|maroon|lime|olive|aqua|fuchsia)\b/.test(bare)) add(d, "named colour", v);
    if (/gradient\(/.test(v)) add(d, "gradient", v);
    if (/drop-shadow\(/.test(v)) add(d, "shadow", v);
    if (/(?:^|-)shadow$/.test(d.prop) && !/^(?:none|var\(--ds-[a-z0-9-]+\)(?:\s*,\s*var\(--ds-[a-z0-9-]+\))*)$/.test(v)) add(d, "shadow", v);
    if (/radius$/.test(d.prop) && !/^(?:0|inherit|var\(--ds-[a-z0-9-]+\))$/.test(v)) add(d, "radius", v);
    if (d.prop === "font-size" && !/^(?:inherit|var\(--ds-[a-z0-9-]+\))$/.test(v)) add(d, "font-size", v);
    if (d.prop === "font" && /\d/.test(bare)) add(d, "font-size", v);
    if (/^(?:transition|animation)/.test(d.prop) && /(?<![\w-])\d*\.?\d+m?s\b/.test(bare)) add(d, "duration", v);
    if (d.prop === "z-index" && !/^var\(--ds-z-[a-z-]+\)$/.test(v)) add(d, "z-index", v);
  }
  return out;
}

// Tailwind classes that carry a visual value (colour, gradient, shadow, radius, type size, layer, motion, opacity).
// Layout utilities (flex, gap, size, padding, ...) are allowed (U2: Tailwind for layout).
const TW_VISUAL = new RegExp("^(?:" + [
  "bg-.+", "text-(?!(?:left|center|right|justify|start|end|wrap|nowrap|balance|pretty|ellipsis|clip)$).+",
  "border-(?!(?:[trblxyse]|[trblxyse]-\\d+|\\d+|solid|dashed|dotted|double|none|hidden|collapse|separate|spacing.*)$)[a-z].*",
  "(?:ring|outline|divide|decoration|accent|caret|fill|stroke|from|via|to)-.+", "shadow(?:-.+)?", "rounded(?:-.+)?",
  "(?:z|opacity|duration|delay|ease)-.+", "transition(?:-.+)?", "animate-.+",
].join("|") + ")$");
const STYLE_KEYS = /\b(fontSize|zIndex|boxShadow|textShadow|borderRadius|transition\w*|animation\w*|color|background\w*|border\w*Color|outlineColor|opacity|filter)\s*:\s*([^,}\n]+)/g;

function scriptText(rel: string, source?: string): string {     // block and line comments to spaces (not "://" in strings)
  return blanked(source ?? read(rel)).replace(/(^|[^:"'`\\])\/\/[^\n]*/g, (m, p) => p + " ".repeat(m.length - p.length));
}
function scriptFindings(rel: string, source?: string): Finding[] {
  const t = scriptText(rel, source);
  const out: Finding[] = [];
  const add = (index: number, kind: string, text: string) => out.push({ file: rel, line: lineOf(t, index), kind, text });
  for (const m of t.matchAll(/#[0-9a-fA-F]{3,8}\b/g)) add(m.index!, "hex", m[0]);
  for (const m of t.matchAll(/(?<![a-z-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(\s*[\d.][^)]*\)/g)) add(m.index!, "rgb", m[0]);   // also inside a Tailwind class (_rgba)
  for (const m of t.matchAll(/\b(?:linear|radial|conic)-gradient\(/g)) add(m.index!, "gradient", m[0]);
  for (const m of t.matchAll(/style=\{\{([^}]*)\}\}/g)) {
    for (const s of m[1].matchAll(STYLE_KEYS)) {
      const v = s[2].trim();
      if (!/var\(/.test(v) && !/^["'](?:none|transparent|inherit|currentColor)["']$/.test(v)) add(m.index!, "style attribute", `${s[1]}: ${v}`);
    }
  }
  for (const m of t.matchAll(/"[^"\n]*"|'[^'\n<>{}]*'|`[^`]*`/g)) {
    for (const tok of m[0].slice(1, -1).split(/\s+/)) {
      const util = tok.replace(/^(?:[a-z0-9-]*(?:\[[^\]]*\])?[a-z0-9-]*:)+/, "");
      if (util && TW_VISUAL.test(util)) add(m.index!, "tailwind", tok);
    }
  }
  return out;
}

const golden = JSON.parse(read("tests/design-system/legacy-golden.json")) as { base: string; files: string[]; cases: Record<string, string> };
const GOLDEN_CLASSES = new Set(Object.values(golden.cases).flatMap((html) => [...html.matchAll(/class="([^"]*)"/g)].flatMap((m) => m[1].split(/\s+/))));

function allowed(f: Finding, used: Set<Allow>, list: Allow[] = ALLOW): boolean {
  for (const a of list) {
    const fileOk = a.file.endsWith("/*") ? f.file.startsWith(a.file.slice(0, -1)) : f.file === a.file;
    if (!fileOk || a.kind !== f.kind || (a.text !== undefined && a.text !== f.text)) continue;
    if (a.kind === "tailwind" && !GOLDEN_CLASSES.has(f.text)) continue;      // legacy only: the class must be legacy output
    used.add(a);
    return true;
  }
  return false;
}

test("(a) no visual literal outside tokens.css (CSS of the design system, the showcase and the module)", () => {
  const used = new Set<Allow>();
  const all = GUARDED_CSS.flatMap((f) => cssFindings(f));
  const bad = all.filter((f) => !farmingOwner(f) && !allowed(f, used, CSS_ALLOW));
  assert.deepEqual(bad.map((f) => `${f.file}:${f.line} [${f.kind}] ${f.text}`), []);
  assert.deepEqual(CSS_ALLOW.filter((a) => !used.has(a)).map((a) => `${a.file} ${a.kind} ${a.text ?? ""}`), [], "unused allowlist entries");
  // each owner value once, on exactly the two Dashboard scopes
  const owner = parseCss(DASHBOARD_CSS[0]).filter((b) => b.decls.some((d) => d.prop.startsWith("--dashboard-") && /^#/.test(d.value)));
  assert.deepEqual(owner.map((b) => b.prelude), [".dashboard-scope, .mini-dashboard-scope"]);
  // the Farming owner values: one block, .farming-page, outside any at-rule; the rule is used (not a dead exception)
  assert.ok(FARMING_OWNER.length > 40);
  assert.deepEqual(farmingOwnerBlocks().map((b) => [b.prelude, b.at.join(" ")]), [[".farming-page", ""]]);
  assert.ok(all.some(farmingOwner), "the Farming owner values are read by the guard");
});

test("(a) no visual literal in the scripts of components/ui, the design system and the module (allowlist with reasons)", () => {
  const used = new Set<Allow>();
  const findings = GUARDED_TS.flatMap((f) => scriptFindings(f));
  const bad = findings.filter((f) => !allowed(f, used));
  assert.deepEqual(bad.map((f) => `${f.file}:${f.line} [${f.kind}] ${f.text}`), []);
  // every allowlist entry is still needed and gives a reason
  assert.deepEqual(ALLOW.filter((a) => !used.has(a)).map((a) => `${a.file} ${a.kind} ${a.text ?? ""}`), [], "unused allowlist entries");
  for (const a of ALLOW) assert.ok(a.reason.length > 40, `${a.file}: a reason is required`);
  // the legacy rgba literal is legacy output too
  assert.ok([...GOLDEN_CLASSES].some((c) => c.includes("rgba(255,255,255,0.15)")), "the allowed legacy rgba() is in the legacy golden");
});

test("(a) the guard itself finds literals (self-check on synthetic input)", () => {
  const css = ".ds-x { color: #fff; background: linear-gradient(red, blue); box-shadow: 0 1px 2px var(--ds-a); border-radius: 3px; font-size: 12px; animation: ds-fade 120ms; z-index: 5; }\n"
    + ".ds-y { color: rgba(var(--ds-white-rgb), 0.5); box-shadow: var(--ds-a), var(--ds-b); border-radius: var(--ds-radius-sm); animation: ds-fade var(--ds-dur-fast) var(--ds-ease); z-index: var(--ds-z-menu); }\n";
  const found = cssFindings("selfcheck.css", css);
  const kinds = new Set(found.map((f) => f.kind));
  for (const k of ["hex", "named colour", "gradient", "shadow", "radius", "font-size", "duration", "z-index"]) assert.ok(kinds.has(k), `self-check finds ${k}`);
  assert.deepEqual(found.filter((f) => f.line === 2), [], "token forms pass");
  assert.ok(TW_VISUAL.test("text-[11px]") && TW_VISUAL.test("rounded-lg") && TW_VISUAL.test("bg-white") && TW_VISUAL.test("z-50"));
  assert.ok(!TW_VISUAL.test("text-left") && !TW_VISUAL.test("border") && !TW_VISUAL.test("flex") && !TW_VISUAL.test("size-[18px]"));
  // (class names that production already uses: Tailwind scans this file too)
  const tsx = 'export const A = () => <div className="flex gap-2 bg-sidebar shadow-2xl" style={{ color: "#fff", fontSize: 12, zIndex: "var(--ds-z-menu)" }}>'
    + '<span style={{ background: "linear-gradient(#000, #111)" }} /></div>;\n';
  const s = scriptFindings("src/components/ui/selfcheck.tsx", tsx);
  for (const k of ["hex", "gradient", "style attribute", "tailwind"]) assert.ok(s.some((f) => f.kind === k), `script self-check finds ${k}`);
  assert.ok(!s.some((f) => f.text.includes("zIndex")), "a token value passes");
  assert.deepEqual(s.filter((f) => f.kind === "tailwind").map((f) => f.text), ["bg-sidebar", "shadow-2xl"]);
  // a Tailwind visual class in components/ui is accepted only when the legacy golden contains it
  assert.equal(allowed({ file: "src/components/ui/selfcheck.tsx", line: 1, kind: "tailwind", text: "shadow-2xl" }, new Set()), false);
});

// ================================================================================================ (b) scoping
test("(b) tokens.css declares only --ds-* properties, at :root or on .ds-root", () => {
  for (const b of tokenBlocks) {
    if (b.prelude.startsWith("@")) { assert.equal(b.decls.length, 0); continue; }
    for (const s of selectors(b.prelude)) assert.ok(s === ":root" || s.startsWith(".ds-root"), `tokens.css:${b.line} selector ${s}`);
    for (const d of b.decls) assert.ok(d.prop.startsWith("--ds-"), `tokens.css:${d.line} declares ${d.prop}`);
  }
  assert.ok(Object.keys(ROOT).length > 200, "the :root token block is read");
});

test("(b) every --ds-* in use is declared; outside tokens.css a --ds-* property only aliases another token", () => {
  const declared = new Set<string>();
  for (const f of [TOKENS, ...GUARDED_CSS]) for (const b of parseCss(f)) for (const d of b.decls) {
    if (!d.prop.startsWith("--ds-")) continue;
    declared.add(d.prop);
    if (f !== TOKENS) assert.match(d.value, /^var\(--ds-[a-z0-9-]+\)$/, `${f}:${d.line} ${d.prop} aliases a token`);
  }
  const missing: string[] = [];
  for (const f of [TOKENS, ...GUARDED_CSS]) for (const m of blanked(read(f)).matchAll(/var\((--ds-[a-z0-9-]+)/g)) if (!declared.has(m[1])) missing.push(`${f}: ${m[1]}`);
  for (const f of GUARDED_TS) for (const m of scriptText(f).matchAll(/--ds-[a-z0-9]+(?:-[a-z0-9]+)*(?![-a-z0-9*])/g)) if (!declared.has(m[0])) missing.push(`${f}: ${m[0]}`);
  for (const m of read("src/design-system/README.md").matchAll(/--ds-[a-z0-9]+(?:-[a-z0-9]+)*(?![-a-z0-9*…])/g)) if (!declared.has(m[0])) missing.push(`README: ${m[0]}`);
  assert.deepEqual(missing, []);
});

test("(b) every rule is scoped: .ds-* (base, components), .sc-* / .ds-* (showcase), a .km-* class (module), an .ob-* class (onboarding), an .up-* class (update card)", () => {
  const bad: string[] = [];
  const check = (files: string[], ok: (s: string) => boolean) => {
    for (const f of files) for (const b of parseCss(f)) if (isRule(b)) for (const s of selectors(b.prelude)) if (!ok(s)) bad.push(`${f}:${b.line} ${s}`);
  };
  check(DS_CSS, (s) => s.startsWith(".ds-") || s.startsWith(":where(.ds-root) "));     // :where = zero-specificity element defaults
  check(SHOWCASE_CSS, (s) => s.startsWith(".sc-") || s.startsWith(".ds-"));
  check(MODULE_CSS, (s) => /\.km-/.test(s));
  check(ONBOARDING_CSS, (s) => /\.ob-/.test(s));
  check(APP_SHELL_CSS, (s) => s.startsWith(".app-shell"));
  check(DASHBOARD_CSS, (s) => /^\.(?:mini-)?dashboard(?![a-z])/.test(s));
  check(FARMING_CSS, (s) => /^\.farming(?![a-z])/.test(s));
  check(PATROL_CSS, (s) => /^\.patrol-area(?![a-z])/.test(s));
  assert.ok(PATROL_CSS.length > 0, "the patrol area editor's stylesheet is checked");
  assert.ok(ONBOARDING_CSS.length > 0, "the onboarding stylesheet is checked");
  check(UPDATE_CSS, (s) => /\.up-/.test(s));
  assert.ok(UPDATE_CSS.length > 0, "the update card's stylesheet is checked");
  assert.deepEqual(bad, []);
});

test("(b) cascade layers: components in Tailwind's 'components' layer, element defaults in 'base', so utilities win", () => {
  assert.match(read("src/design-system/tokens.css"), /^@layer theme, base, components, utilities;$/m);
  const outside = (f: string, layer: string, pick: (prelude: string) => boolean) =>
    parseCss(f).filter((b) => isRule(b) && pick(b.prelude) && !b.at.includes(`@layer ${layer}`)).map((b) => `${f}:${b.line} ${b.prelude}`);
  assert.deepEqual(outside("src/design-system/components.css", "components", () => true), []);
  // the scope's text defaults and the :where element defaults; the focus ring, scrollbars and reduced motion stay unlayered
  assert.deepEqual(outside("src/design-system/base.css", "base", (p) => p === ".ds-root" || p.startsWith(":where(")), []);
  const unlayered = parseCss("src/design-system/base.css").filter((b) => isRule(b) && b.at.some((a) => a.startsWith("@layer")))
    .flatMap((b) => selectors(b.prelude)).filter((s) => /focus-visible|scrollbar/.test(s));
  assert.deepEqual(unlayered, []);
});

test("(b) the stylesheets are imported only where allowed", () => {
  const imports: Record<string, string[]> = {};
  for (const f of walk("src").filter((x) => SCRIPT.test(x))) {
    for (const m of scriptText(f).matchAll(/import\s+(?:[^"';]*?\s+from\s+)?["']([^"']+)["']/g)) (imports[m[1]] ??= []).push(f);
  }
  const who = (re: RegExp) => [...new Set(Object.entries(imports).filter(([spec]) => re.test(spec)).flatMap(([, fs_]) => fs_))].sort();
  assert.deepEqual(who(/design-system\/(?:tokens|base|components)\.css$/), ["src/components/ui/ds-scope.tsx"]);
  assert.deepEqual(who(/showcase\.css$/), ["src/design-system/showcase/Showcase.tsx"]);
  assert.deepEqual(who(/keyboardMapping\.[a-z]+\.css$/), [`${MODULE}/KeyboardMappingPage.tsx`]);
  assert.deepEqual(who(/onboarding\.css$/), [`${ONBOARDING}/index.tsx`]);
  assert.deepEqual(who(/\/update\.css$/), [`${UPDATE}/view.tsx`]);
  assert.deepEqual(who(/appShell\.css$/), [APP_SHELL]);
  assert.deepEqual(who(/dashboard\/dashboard\.css$/), [...DASHBOARD, HISTORY_SCREEN].sort());
  assert.deepEqual(who(/(?:^|\/)history\.css$/), [HISTORY_SCREEN]);
  assert.deepEqual(who(/farming\/farming\.css$/), FARMING);
  assert.deepEqual(who(/patrolArea\.css$/), [`${PATROL}/PatrolAreaDialog.tsx`]);
  // DsScope (the only path to the stylesheets) is used by the module, the showcase, the onboarding wizard, the update
  // card, the Dashboard screens and the app shell's navigation region (checked below) only; no other ui file imports it
  const scopes = who(/(?:^|\/)ds-scope$/);
  for (const f of scopes) assert.ok(f.startsWith(`${MODULE}/`) || f.startsWith("src/design-system/showcase/") || f.startsWith(`${ONBOARDING}/`)
    || f.startsWith(`${UPDATE}/`) || f === APP_SHELL || DASHBOARD.includes(f) || FARMING.includes(f) || f === ALERTS || f.startsWith(`${PATROL}/`)
    || f === HISTORY_SCREEN, `${f} imports ds-scope`);
  for (const f of [...DASHBOARD, ...FARMING, `${PATROL}/PatrolAreaDialog.tsx`, HISTORY_SCREEN]) assert.ok(scopes.includes(f), `${f} renders inside a DsScope`);
  assert.ok(scopes.includes(`${ONBOARDING}/index.tsx`), "the wizard renders inside a DsScope");
  assert.ok(scopes.includes(`${UPDATE}/view.tsx`), "the update card renders inside a DsScope");
});

// the one file that mounts the Keyboard Mapping module in the app (C-8): it names the module, never a stylesheet or the scope
const KM_HOST = "src/screens/keyboard.tsx";

test("(b) production files do not reference the design system (incremental adoption, U1)", () => {
  // the onboarding wizard is a design-system screen itself (guarded above like the module); App.tsx mounts it by name;
  // the Keyboard Mapping host may name the module only (checked here)
  assert.doesNotMatch(read(KM_HOST), /ds-scope|DsScope|design-system|--ds-|ds-root|\.css/);
  // the app shell (owner specification 2026-12-09): ONE DsScope, around the sidebar's brand and navigation; apart from
  // that scope, the shared NavItem / ProductMark and its own stylesheet (guarded above) it names nothing of the design
  // system, so the screens, the header controls, the account panel and the dashboards keep their legacy markup
  const shell = scriptText(APP_SHELL);
  assert.equal(shell.match(/<DsScope\b/g)?.length, 1, "the shell renders one DsScope");
  assert.match(shell, /<DsScope className="app-shell__sidebar-scope">/);
  const rest = shell.replace(/^import .*["'](?:@\/components\/ui\/(?:ds-scope|nav-item|product-mark)|\.\/styles\/appShell\.css)["'];\r?$/gm, "")
    .replace(/<\/?DsScope\b/g, "");
  assert.doesNotMatch(rest, /ds-scope|DsScope|design-system|--ds-|ds-root|keyboard-mapping/);
  // the Alerts page: ONE switch-only DsScope (no tooltip layer) around the notification switch; apart from that scope
  // and its import it names nothing of the design system
  const alerts = scriptText(ALERTS);
  assert.equal(alerts.match(/<DsScope\b/g)?.length, 1, "the Alerts page renders one DsScope");
  assert.match(alerts, /<DsScope tooltips=\{false\} className="mt-0\.5 flex-none">\s*<Switch\b[^<]*?\/>\s*<\/DsScope>/);
  assert.doesNotMatch(alerts.replace(/^import .*["']@\/components\/ui\/ds-scope["'];\r?$/gm, "").replace(/<\/?DsScope\b/g, ""),
    /ds-scope|DsScope|design-system|--ds-|ds-root|keyboard-mapping/);
  const production = [
    ...walk("src").filter((f) => !f.startsWith("src/components/ui/") && !f.startsWith("src/design-system/") && !f.startsWith(`${MODULE}/`)
      && !f.startsWith(`${ONBOARDING}/`) && !f.startsWith(`${UPDATE}/`) && f !== KM_HOST && f !== APP_SHELL && !APP_SHELL_CSS.includes(f)
      && !DASHBOARD.includes(f) && !DASHBOARD_CSS.includes(f) && !FARMING.includes(f) && !FARMING_CSS.includes(f) && f !== ALERTS
      && !f.startsWith(`${PATROL}/`) && !f.startsWith(`${HISTORY}/`)),
    "index.html", "vite.config.ts",
  ];
  assert.ok(production.includes("src/index.css") && production.some((f) => f.startsWith("src/screens/")));
  const bad = production.filter((f) => /ds-scope|DsScope|design-system|--ds-|ds-root|keyboard-mapping/.test(read(f)));
  assert.deepEqual(bad, []);
});

// ================================================================================================ (c) legacy identity
test("(c) legacy identity: outside a DsScope every legacy case renders exactly the base markup", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const current = (await renderCases()) as Record<string, string>;
  assert.equal(golden.base, "97cd38c");
  assert.equal(Object.keys(golden.cases).length, 74);
  for (const f of golden.files) assert.ok(fs.existsSync(path.join(WEBUI, f)), `${f} still exists`);
  assert.deepEqual(Object.keys(current).sort(), Object.keys(golden.cases).sort());
  // line endings normalised: on a core.autocrlf=true checkout a multi-line class literal renders CRLF (QA F2)
  const lf = (s: string | undefined) => s?.replace(/\r\n?/g, "\n");
  for (const [name, html] of Object.entries(golden.cases)) assert.equal(lf(current[name]), lf(html as string), `legacy markup changed: ${name}`);
});

// ================================================================================================ (d) design-system markup
test("(d) a disabled control with a reason is ONE focusable button; nav items; the stale badge's own cue", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "ds-cases.tsx")) as Record<string, string>;
  const root = (h: string) => /^<div class="ds-root">(<(\w+) [^>]*>)/.exec(h)!;      // the component's own element
  const attr = (tag: string, a: string) => new RegExp(` ${a}="([^"]*)"`).exec(tag)?.[1];
  const described = (h: string) => { const id = attr(root(h)[1], "aria-describedby"); return id ? new RegExp(`<span id="${id}" hidden="">([^<]*)</span>`).exec(h)?.[1] : undefined; };
  // review m1: aria-disabled (no native disabled, so it keeps the focus and the tooltip), no wrapper, the reason linked
  for (const k of ["Button reason", "IconButton reason", "NavItem disabled link"]) {
    const [, tag, name] = root(c[k]);
    assert.equal(name, "button", k);
    assert.equal(attr(tag, "aria-disabled"), "true", k);
    assert.ok(!/ disabled=""/.test(tag) && !/tabindex/.test(c[k]), `${k}: focusable without a wrapper`);
    assert.equal(described(c[k]), "Reason one", k);
  }
  // the same element enabled and disabled, so toggling `disabled` never remounts it (the focus stays on it)
  const shape = (h: string) => root(h)[1].replace(/ (aria-disabled|aria-describedby|data-ds-tip)="[^"]*"/g, "");
  assert.equal(shape(c["Button reason"]), shape(c["Button reason, enabled"]));
  assert.ok(/ disabled=""/.test(root(c["Button disabled"])[1]), "without a reason: the native disabled button");
  // a tip that only repeats the name is no description (an icon button's default tip); a tip that adds to it is (nit 12)
  assert.equal(attr(root(c["IconButton"])[1], "aria-describedby"), undefined);
  assert.equal(described(c["Button reason, enabled"]), "Reason one");
  assert.equal(attr(root(c["NavItem collapsed"])[1], "aria-describedby"), undefined);
  // review M3: the active item without href is an operable button with aria-current; a disabled item never is a link
  assert.deepEqual([root(c["NavItem active"])[2], attr(root(c["NavItem active"])[1], "aria-current")], ["button", "page"]);
  assert.ok(!/href=/.test(c["NavItem disabled link"]));
  assert.equal(root(c["NavItem link"])[2], "a");
  // U3 (review m5): stale carries its clock even without an icon prop; another icon replaces it
  assert.ok(c["Badge stale"].includes("lucide-clock"));
  assert.ok(!c["Badge stale, own icon"].includes("lucide-clock") && c["Badge stale, own icon"].includes("lucide-plus"));
});

// ================================================================================================ design rules
test("type: 11px minimum; --ds-fs-tiny (10px) only at the four documented keyboard places", () => {
  for (const b of tokenBlocks) for (const d of b.decls) {
    if (!d.prop.startsWith("--ds-fs-")) continue;
    const px = /^(\d+(?:\.\d+)?)px$/.exec(d.value);
    assert.ok(px, `${d.prop}: ${d.value} is px`);
    if (d.prop === "--ds-fs-tiny") assert.equal(Number(px![1]), 10);
    else assert.ok(Number(px![1]) >= 11, `${d.prop} ${d.value} >= 11px`);
  }
  const uses: string[] = [];
  // the at-rule is compared without its name (Tailwind scans this file, and that name is also a utility name); the
  // query names the board's container, kmboard
  for (const f of GUARDED_CSS) for (const b of parseCss(f)) for (const d of b.decls) if (d.value.includes("--ds-fs-tiny")) uses.push(`${b.at.join(" ").replace(/^@\S+\s+/, "")} | ${b.prelude}`);
  const k = (key: string, part: string, mini = false) => `${mini ? ".km-board--mini" : ".km-board:not(.km-board--mini)"} .km-key[data-key="${key}"] .km-key__${part}`;
  assert.deepEqual(uses.sort(), [
    `kmboard (width < 294px) | ${k("F10", "label", true)}`,
    `kmboard (width < 797px) | ${k("Pause", "label")}`,
    `kmboard (width < 803px) | ${k("PrintScreen", "sub")}`,
    `kmboard (width < 834px) | ${k("Home", "label")}`,
  ]);
  // scripts name the token only to show the scale in the showcase
  assert.deepEqual(GUARDED_TS.filter((f) => scriptText(f).includes("--ds-fs-tiny")), ["src/design-system/showcase/Showcase.tsx"]);
});

test("breakpoints: @media rules use only the documented values (breakpoints.ts)", async () => {
  const { BREAKPOINTS } = await import("../src/design-system/breakpoints.ts");
  assert.deepEqual((Object.values(BREAKPOINTS) as number[]).sort((a, b) => a - b), [640, 760, 899, 1099, 1279]);
  const allowed = new Set([
    `@media (max-width: ${BREAKPOINTS.condensed}px)`, `@media (max-width: ${BREAKPOINTS.compact}px)`, `@media (max-width: ${BREAKPOINTS.narrow}px)`,
    `@media (max-height: ${BREAKPOINTS.short}px)`, `@media (max-width: ${BREAKPOINTS.compact}px) and (max-height: ${BREAKPOINTS.shortCompact}px)`,
    "@media (prefers-reduced-motion: reduce)",
  ]);
  const bad = [TOKENS, ...GUARDED_CSS].flatMap((f) => parseCss(f).filter((b) => b.prelude.startsWith("@media") && !allowed.has(b.prelude)).map((b) => `${f}:${b.line} ${b.prelude}`));
  assert.deepEqual(bad, []);
});

test("colour tokens: every --ds-x-rgb triplet equals its --ds-x hex", () => {
  for (const [name, v] of Object.entries(ROOT)) {
    if (!name.endsWith("-rgb") || !/^\d/.test(v)) continue;
    const base = ROOT[name.slice(0, -4)];
    if (!base || !/^#[0-9A-Fa-f]{6}$/.test(base)) continue;
    assert.deepEqual(v.split(",").map((x) => Number(x.trim())), hexRgb(base), name);
  }
});

test("U4: combat is a distinct coral; red stays reserved for conflict / error / danger", () => {
  // OKLab distance >= 0.05 (about 2.5x the just-noticeable difference 0.02); measured combat vs danger 0.104
  const MIN_DE = 0.05;
  const combat = hexToken("--ds-cat-combat");
  assert.equal(combat.toUpperCase(), "#FF7F50");
  for (const red of ["--ds-danger", "--ds-conflict"]) assert.ok(deltaE(combat, hexToken(red)) >= MIN_DE, `combat vs ${red}: ${deltaE(combat, hexToken(red)).toFixed(3)}`);
  const cats = Object.keys(ROOT).filter((n) => /^--ds-cat-[a-z]+$/.test(n));
  assert.ok(cats.length >= 7);
  for (const c of cats) {
    assert.ok(deltaE(hexToken(c), hexToken("--ds-danger")) >= MIN_DE, `${c} is not the danger red`);
    for (const o of cats) if (o !== c && !["--ds-cat-unassigned", "--ds-cat-reserved"].includes(o) && !["--ds-cat-unassigned", "--ds-cat-reserved"].includes(c)) {
      assert.ok(deltaE(hexToken(c), hexToken(o)) >= MIN_DE, `${c} vs ${o}`);
    }
  }
});

test("U3: stale is a neutral grey, readable, and not a warning or danger colour", () => {
  const stale = hexToken("--ds-stale");
  assert.ok(chroma(stale) <= 0.05, `stale chroma ${chroma(stale).toFixed(3)} (danger ${chroma(hexToken("--ds-danger")).toFixed(3)})`);
  assert.ok(contrast(stale, hexToken("--ds-surface-card")) >= 4.5);
  for (const t of ["--ds-warning", "--ds-danger", "--ds-success"]) assert.ok(deltaE(stale, hexToken(t)) >= 0.05, t);
});

test("disabled: readable (>= 4.5:1), neutral, never by opacity or filter", () => {
  const fg = hexToken("--ds-disabled-fg");
  for (const bg of ["--ds-disabled-bg", "--ds-surface-card", "--ds-bg-app", "--ds-surface-elevated"]) {
    assert.ok(contrast(fg, hexToken(bg)) >= 4.5, `disabled label on ${bg}: ${contrast(fg, hexToken(bg)).toFixed(2)}`);
  }
  const bad: string[] = [];
  for (const f of GUARDED_CSS) for (const b of parseCss(f)) {
    // a selector that matches a disabled state (":not(:disabled)" excludes it)
    const disabled = selectors(b.prelude).some((s) => /:disabled|\[disabled\]|\[data-disabled\]|aria-disabled|--disabled/.test(s.replace(/:not\([^)]*\)/g, "")));
    if (!isRule(b) || !disabled) continue;
    for (const d of b.decls) {
      if ((d.prop === "opacity" && d.value !== "1") || (d.prop === "filter" && d.value !== "none")) bad.push(`${f}:${d.line} ${b.prelude} { ${d.prop}: ${d.value} }`);
    }
  }
  assert.deepEqual(bad, []);
});

// (the words of this test avoid the bare utility name of the focus outline: Tailwind scans this file)
test("focus: one focus-ring token (>= 3:1 on every surface); a focus rule never removes the outline without its replacement", () => {
  const token = /^2px solid (#[0-9A-Fa-f]{6})$/.exec(ROOT["--ds-focus-ring"]);
  assert.ok(token, "--ds-focus-ring is a 2px solid colour");
  for (const bg of ["--ds-bg-app", "--ds-surface-card", "--ds-surface-elevated", "--ds-surface-input", "--ds-tooltip-bg"]) {
    assert.ok(contrast(token![1], hexToken(bg)) >= 3, `focus outline on ${bg}: ${contrast(token![1], hexToken(bg)).toFixed(2)}`);
  }
  const FOCUS = "var(--ds-focus-ring)";
  const blocks = GUARDED_CSS.flatMap((f) => parseCss(f).map((b) => ({ f, b })));
  const outlines = blocks.flatMap(({ f, b }) => b.decls.filter((d) => d.prop === "outline").map((d) => ({ f, b, d })));
  // every visible outline of a focus rule is the token (other outlines are state marks, e.g. a changed slot)
  for (const { f, b, d } of outlines) if (/:focus/.test(b.prelude) && !/^(?:none|0)$/.test(d.value)) assert.equal(d.value, FOCUS, `${f}:${d.line} ${b.prelude}`);
  const removed = outlines.filter(({ b, d }) => /^(?:none|0)$/.test(d.value) && /:focus/.test(b.prelude));
  // the one documented exception (README "Focus"): the card around a whole-card control carries the outline
  const replacedBy: Record<string, string> = {
    ".km-pcard__select:focus-visible": ".km-pcard:has(.km-pcard__select:focus-visible)",
  };
  // the key menu's items show the shared outline on keyboard focus, distinct from the hover fill (review m2)
  assert.ok(blocks.some(({ b }) => b.prelude === ".km-menu__item:focus-visible" && b.decls.some((d) => d.prop === "outline" && d.value === FOCUS)), "key menu focus outline");
  const plain = (s: string) => s.replace(/:not\([^)]*\)/g, "");
  const shared = blocks.filter(({ b }) => b.prelude.startsWith(".km-menu__item") && selectors(b.prelude).some((s) => /:hover/.test(plain(s)))
    && selectors(b.prelude).some((s) => /:focus/.test(plain(s))));
  assert.deepEqual(shared.map(({ b }) => b.prelude), [], "the menu's hover rule is not also its focus style");
  for (const { f, b } of removed) {
    const by = replacedBy[b.prelude];
    assert.ok(by, `${f}:${b.line} ${b.prelude} removes the focus outline`);
    assert.ok(blocks.some(({ b: o }) => o.prelude === by && o.decls.some((d) => d.prop === "outline" && d.value === FOCUS)), `${by} carries the focus outline`);
  }
  assert.ok(blocks.some(({ b }) => b.prelude === ".ds-root :focus-visible" && b.decls.some((d) => d.value === FOCUS)), "the base focus rule");
});
