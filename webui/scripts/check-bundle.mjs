/* The app's build carries no preview text (Keyboard Mapping spec C-8's no-fixture-text check; review MINOR-1 / N-3):
   no "mock" wording in any case, no "placeholder in this preview", no "‹…›" placeholder mark (C-7), no name of the
   preview's mock item catalog. It reads
   the production build (`npm run build` -> ../msbot/ui/web/assets/*.js).

   `npm run check:bundle` builds, then runs this file: at the release gate the check never skips (no build = failure).
   tests/keyboard-mapping-wiring.test.ts runs the same check inside `npm test`, skipping when there is no build or the
   build is older than src. */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const WEBUI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const ASSETS = path.resolve(WEBUI, "../msbot/ui/web/assets");

/** ALLOWED: one CLASS NAME, no text. Since C-7 the import dialog shows the bot's real picture in the existing picture
    frame, whose class names (km-mock-pic, __frame, __bar, __name, __label) belong to the page stylesheet
    (keyboardMapping.page.css). Renaming them is a .css edit, reserved for the owner's visual specification; the user
    never sees a class name. The mock picture itself and its texts are preview-only (preview/MockPicture.tsx). Remove
    this entry when the stylesheet renames the frame. */
export const MOCK_ALLOWED = ["km-mock-pic"];

/** the build's script files (empty: no build) */
export function bundleFiles(dir = ASSETS) {
  return fs.existsSync(dir) ? fs.readdirSync(dir).filter((f) => f.endsWith(".js")).map((f) => path.join(dir, f)) : [];
}

/** the preview's mock item names, except the words the app itself uses in its texts: the functions Attack ("Attack key")
    and Jump, and the generic entries every catalog has (GENERIC_IDS; the picker names them when nothing matches) */
export async function mockNames() {
  const src = (p) => pathToFileURL(path.join(WEBUI, "src/features/keyboard-mapping", p)).href;
  const { MOCK_CATALOG } = await import(src("preview/mockCatalog.ts"));
  const { GENERIC_IDS } = await import(src("state/itemCatalog.ts"));
  return MOCK_CATALOG.items.filter((x) => !GENERIC_IDS.includes(x.id) && x.id !== "attack" && x.id !== "jump").map((x) => x.name);
}

/** every preview text found in the build's script files (empty = clean) */
export async function bundleProblems(files = bundleFiles()) {
  const names = await mockNames();
  const out = [];
  for (const f of files) {
    const js = fs.readFileSync(f, "utf8");
    const rest = MOCK_ALLOWED.reduce((t, a) => t.split(a).join(""), js);
    for (const m of rest.matchAll(/.{0,40}mock.{0,40}/gi)) out.push(`${path.basename(f)}: mock wording: ${m[0]}`);
    if (/placeholder in this preview/i.test(js)) out.push(`${path.basename(f)}: preview wording "placeholder in this preview"`);
    // the spec's placeholder marks ("‹menu path from the owner›"): a text still waiting for the owner's words (C-7)
    for (const m of js.matchAll(/.{0,40}[‹›].{0,40}/g)) out.push(`${path.basename(f)}: placeholder mark: ${m[0]}`);
    for (const n of names) if (js.includes(n)) out.push(`${path.basename(f)}: mock item name "${n}"`);
  }
  return out;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const files = bundleFiles();
  if (!files.length) {
    console.error(`check:bundle: no production build in ${ASSETS}`);
    process.exit(1);
  }
  const problems = await bundleProblems(files);
  for (const p of problems) console.error(`check:bundle: ${p}`);
  if (problems.length) process.exit(1);
  console.log(`check:bundle: ${files.length} file(s), no preview text (allowed: the class name ${MOCK_ALLOWED.join(", ")})`);
}
