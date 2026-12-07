// Writes msbot/ui/web/THIRD_PARTY_NOTICES.txt (run by `npm run build`, after vite build).
//
// Which packages: the RUNTIME dependency closure of webui/package.json ("dependencies", followed recursively through
// each package's own dependencies and installed optional dependencies, resolved like Node does), plus tailwindcss,
// whose generated CSS is part of the bundle. The closure can be a little larger than what the bundler keeps; it is
// never smaller. devDependencies are build tools and are not shipped (the Vite module-preload helper is switched off
// in vite.config.ts, so no Vite code is in the bundle).
//
// For each package: name, version, licence id (package.json) and the licence text from its LICENSE / LICENCE /
// COPYING file (plus its NOTICE file, if any). Fails (exit 1) when a package is missing, its licence is not on the permissive allowlist, or it has
// no licence text (one exception, stated in the file: an MIT package without a licence file gets the standard MIT
// text with the author named in its package.json). No network, no extra npm package. Output is deterministic.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEBUI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.resolve(WEBUI, process.argv[2] ?? "../msbot/ui/web/THIRD_PARTY_NOTICES.txt");
const ALLOWED = new Set(["MIT", "ISC", "Apache-2.0", "0BSD", "BSD-2-Clause", "BSD-3-Clause"]);
const EXTRA = { tailwindcss: "build tool; its generated CSS (base styles and utilities) is part of the bundle" };
const LICENSE_FILE = /^(licen[sc]e|copying)(\.(md|txt|markdown))?$/i;
const NOTICE_FILE = /^notice(\.(md|txt))?$/i;
const MIT_TEXT = `Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.`;

const errors = [];
const readJson = (f) => JSON.parse(fs.readFileSync(f, "utf8"));

/** Node's lookup: <dir>/node_modules/<name>, walking up from the requiring package. */
function resolve(name, from) {
  for (let d = from; d.startsWith(WEBUI); d = path.dirname(d)) {         // never outside webui/
    const p = path.join(d, "node_modules", name, "package.json");
    if (fs.existsSync(p)) return path.dirname(p);
    if (d === WEBUI) break;
  }
  return null;
}

const found = new Map();                                   // package dir -> {pkg, note}
function walk(name, from, note = null) {
  const dir = resolve(name, from);
  if (!dir) { errors.push(`not installed: ${name} (needed by ${path.relative(WEBUI, from) || "webui"})`); return; }
  if (found.has(dir)) return;
  const pkg = readJson(path.join(dir, "package.json"));
  found.set(dir, { pkg, note });
  for (const dep of Object.keys(pkg.dependencies ?? {})) walk(dep, dir);
  for (const dep of Object.keys(pkg.optionalDependencies ?? {})) if (resolve(dep, dir)) walk(dep, dir);
}

const root = readJson(path.join(WEBUI, "package.json"));
for (const dep of Object.keys(root.dependencies ?? {})) walk(dep, WEBUI);
for (const [dep, note] of Object.entries(EXTRA)) {
  const dir = resolve(dep, WEBUI);
  if (!dir) errors.push(`not installed: ${dep}`);
  else if (!found.has(dir)) found.set(dir, { pkg: readJson(path.join(dir, "package.json")), note });
}

function licenceId(pkg) {
  if (typeof pkg.license === "string") return pkg.license;
  if (pkg.license?.type) return pkg.license.type;
  if (Array.isArray(pkg.licenses)) return pkg.licenses.map((l) => l.type ?? l).join(" OR ");
  return "UNKNOWN";
}
function author(pkg) {
  const a = pkg.author;
  return typeof a === "string" ? a.replace(/\s*[<(].*$/, "") : a?.name ?? null;
}

const entries = [...found.entries()].map(([dir, { pkg, note }]) => {
  const id = licenceId(pkg);
  if (!id.split(/ OR /).some((x) => ALLOWED.has(x.replace(/[()]/g, "").trim()))) errors.push(`licence not allowed: ${pkg.name} ${pkg.version} (${id})`);
  const all = fs.readdirSync(dir);
  const lic = all.filter((f) => LICENSE_FILE.test(f)).sort();
  const files = lic.length ? [...lic, ...all.filter((f) => NOTICE_FILE.test(f)).sort()] : [];   // + an Apache NOTICE
  let text, source;
  if (files.length) {
    text = files.map((f) => fs.readFileSync(path.join(dir, f), "utf8").replace(/\r\n/g, "\n").trim()).join("\n\n");
    source = files.map((f) => path.posix.join("node_modules", path.relative(path.join(WEBUI, "node_modules"), dir).split(path.sep).join("/"), f)).join(", ");
  } else if (id === "MIT" && author(pkg)) {
    text = `MIT License\n\nCopyright (c) ${author(pkg)}\n\n${MIT_TEXT}`;
    source = "the package has no licence file: the standard MIT text, with the author named in its package.json";
  } else {
    errors.push(`no licence text: ${pkg.name} ${pkg.version} (${id})`);
    text = ""; source = "MISSING";
  }
  const repo = typeof pkg.repository === "string" ? pkg.repository : pkg.repository?.url ?? pkg.homepage ?? null;
  return { name: pkg.name, version: pkg.version, id, text, source, repo, note };
}).sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));

if (errors.length) {
  console.error("third-party notices: FAILED\n  " + errors.join("\n  "));
  process.exit(1);
}

const RULE = "=".repeat(80), THIN = "-".repeat(80);
const out = [
  "THIRD-PARTY SOFTWARE NOTICES",
  "MS Farm Bot - user interface (msbot/ui/web)",
  "",
  "The user interface bundle contains the following third-party open-source packages. Each is listed with its",
  "version, its licence and the licence text shipped with the package. Generated at build time by",
  "webui/scripts/third-party-notices.mjs from the installed packages.",
  "",
  `Packages (${entries.length}):`,
  ...entries.map((e) => `  ${e.name} ${e.version} (${e.id})${e.note ? ` - ${e.note}` : ""}`),
  "",
  ...entries.flatMap((e) => [RULE, `${e.name} ${e.version}`, `Licence: ${e.id}`, ...(e.repo ? [`Source: ${e.repo}`] : []),
    `Licence text from: ${e.source}`, ...(e.note ? [`Note: ${e.note}`] : []), THIN, e.text, ""]),
].join("\n");

fs.mkdirSync(path.dirname(OUT), { recursive: true });
fs.writeFileSync(OUT, out, "utf8");
console.log(`third-party notices: ${entries.length} packages -> ${path.relative(path.resolve(WEBUI, ".."), OUT).split(path.sep).join("/")}`);
