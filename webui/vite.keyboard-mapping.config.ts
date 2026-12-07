/* PREVIEW ONLY: the dev server for the isolated Keyboard Mapping prototype (keyboard-mapping-preview.html).
   The production build (vite.config.ts, `npm run build`) does not use this file and never sees the module.
   Run from webui/:  npx vite --config vite.keyboard-mapping.config.ts --port 5179 --strictPort
   Local only (127.0.0.1); no proxy, no network services. Not meant for `vite build`. */
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1") } },
  server: { host: "127.0.0.1", port: 5179, strictPort: true, open: false },
  clearScreen: false,
});
