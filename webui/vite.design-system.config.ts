/* DEVELOPMENT ONLY: the dev server for the design-system showcase (design-system.html).
   The production build (vite.config.ts, `npm run build`) does not use this file; index.html and src/App.tsx never
   import the showcase.
   Run from webui/:  npx vite --config vite.design-system.config.ts
   Local only (127.0.0.1, port 5183); no proxy, no network services, no engine connection. Not meant for `vite build`. */
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1") } },
  server: { host: "127.0.0.1", port: 5183, strictPort: true, open: false },
  clearScreen: false,
});
