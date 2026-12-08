/* PREVIEW ONLY: the dev server for the isolated update-card preview (update-preview.html): the production card with
   simulated update states (fixture data, no backend, nothing is sent).
   The production build (vite.config.ts, `npm run build`) does not use this file and never sees the preview.
   Run from webui/:  npx vite --config vite.update-preview.config.ts
   Local only (127.0.0.1, port 5186); no proxy, no network services. A check build of the preview goes to a folder
   given with --outDir (outside the repository); `build.rollupOptions.input` names only the preview page. */
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1") } },
  server: { host: "127.0.0.1", port: 5186, strictPort: true, open: false },
  build: { rollupOptions: { input: "update-preview.html" }, emptyOutDir: true },
  clearScreen: false,
});
