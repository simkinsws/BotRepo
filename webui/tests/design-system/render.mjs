// Test helper (not a test): bundles legacy-cases.tsx (or another cases file of this folder, e.g. ds-cases.tsx) with
// esbuild (already installed as a Vite dependency; no new package) and returns its rendered cases. `srcDir` is the
// "@/..." root: webui/src for the current check, or a folder with the base files for the golden (make-golden.mjs).
// @radix-ui/react-select is replaced by radix-select-stub.tsx.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const WEBUI = path.resolve(HERE, "../..");

function resolveFile(base) {
  for (const ext of ["", ".tsx", ".ts", "/index.tsx", "/index.ts"]) {
    const f = base + ext;
    if (fs.existsSync(f) && fs.statSync(f).isFile()) return f;
  }
  throw new Error(`cannot resolve ${base}`);
}

export async function renderCases(srcDir = path.join(WEBUI, "src"), entry = "legacy-cases.tsx") {
  const result = await build({
    entryPoints: [path.join(HERE, entry)],
    bundle: true, write: false, platform: "node", format: "cjs", target: "node20", jsx: "automatic",
    nodePaths: [path.join(WEBUI, "node_modules")], loader: { ".css": "empty" }, logLevel: "silent",
    define: { "process.env.NODE_ENV": '"production"' },
    plugins: [{
      name: "paths",
      setup(b) {
        b.onResolve({ filter: /^@\// }, (a) => ({ path: resolveFile(path.join(srcDir, a.path.slice(2))) }));
        b.onResolve({ filter: /^@radix-ui\/react-select$/ }, () => ({ path: path.join(HERE, "radix-select-stub.tsx") }));
      },
    }],
  });
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "ds1-legacy-")), "cases.cjs");
  fs.writeFileSync(file, result.outputFiles[0].text);
  try {
    return createRequire(import.meta.url)(file).cases();
  } finally {
    fs.rmSync(path.dirname(file), { recursive: true, force: true });
  }
}
