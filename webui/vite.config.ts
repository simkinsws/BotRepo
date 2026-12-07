import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

/* The Qt build: relative asset paths (the app loads index.html from disk) into msbot/ui/web, emptied first.
   No module-preload polyfill: one chunk, Chromium supports modulepreload, and no Vite code ends up in the bundle
   (see scripts/third-party-notices.mjs). */
export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1") } },
  build: { outDir: "../msbot/ui/web", emptyOutDir: true, modulePreload: { polyfill: false } },
});
