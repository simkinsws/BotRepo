/* PREVIEW ONLY entry (update-preview.html, served by vite.update-preview.config.ts). It imports the production base
   stylesheet read-only so the page matches the app, and renders the update card with simulated payloads. Nothing in
   index.html or src/App.tsx imports this. */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../../../index.css";
import { PreviewShell } from "./PreviewShell";

createRoot(document.getElementById("root")!).render(<StrictMode><PreviewShell /></StrictMode>);
