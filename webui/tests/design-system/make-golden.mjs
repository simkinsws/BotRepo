// Generates tests/design-system/legacy-golden.json from the BASE production components (not from the working tree):
// every file of webui/src/components/ui and webui/src/lib/utils.ts is read with `git show <commit>:<path>` into a
// temporary folder, bundled with legacy-cases.tsx and rendered outside any DsScope.
// Run from webui/:  node tests/design-system/make-golden.mjs 97cd38c
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { WEBUI, renderCases } from "./render.mjs";

const commit = process.argv[2] ?? "97cd38c";
const git = (...a) => execFileSync("git", a, { cwd: WEBUI, encoding: "utf8", maxBuffer: 1 << 26 });
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ds1-golden-"));
try {
  const files = git("ls-tree", "-r", "--name-only", commit, "--", "src/components/ui", "src/lib/utils.ts").split("\n").filter(Boolean);
  for (const f of files) {
    const rel = f.replace(/^webui\//, "");
    const out = path.join(tmp, rel);
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(out, git("show", `${commit}:webui/${rel}`));
  }
  const cases = await renderCases(path.join(tmp, "src"));
  const golden = { base: git("rev-parse", "--short", commit).trim(), files: files.map((f) => f.replace(/^webui\//, "")), cases };
  fs.writeFileSync(path.join(WEBUI, "tests/design-system/legacy-golden.json"), JSON.stringify(golden, null, 1) + "\n");
  console.log(`legacy golden: ${Object.keys(cases).length} cases from ${golden.base} (${golden.files.length} files)`);
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
