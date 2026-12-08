/* PREVIEW ONLY: the dev server for the isolated update-card preview (update-preview.html): the production card with
   simulated update states (fixture data, no backend, nothing is sent).
   The production build (vite.config.ts, `npm run build`) does not use this file and never sees the preview.
   Run from webui/:  npx vite --config vite.update-preview.config.ts
   Local only (127.0.0.1, port 5186); no proxy, no network services. Not meant for `vite build` (no build section, so
   nothing here names or empties an output folder). A check build goes OUTSIDE the repository with every build option
   given inline, for example through Vite's API from webui/:
     build({ configFile: "vite.update-preview.config.ts",
             build: { outDir: "<a scratch folder>", emptyOutDir: true, rollupOptions: { input: "update-preview.html" } } }) */
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1") } },
  server: { host: "127.0.0.1", port: 5186, strictPort: true, open: false },
  clearScreen: false,
});
