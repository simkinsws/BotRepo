/* DEVELOPMENT ONLY entry (design-system.html, served by vite.design-system.config.ts). It imports the production base
   stylesheet read-only, so the page base matches the application, and renders the showcase with mock content only.
   Nothing in index.html or src/App.tsx imports this folder. */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../../index.css";
import { Showcase } from "./Showcase";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Showcase />
  </StrictMode>,
);
