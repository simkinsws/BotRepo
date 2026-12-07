/* PREVIEW ONLY entry (keyboard-mapping-preview.html, served by vite.keyboard-mapping.config.ts). It imports the
   production base stylesheet read-only so the base matches the app, and renders the module inside the fixture
   shell with mock state. Nothing in index.html or src/App.tsx imports this. */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../../../index.css";
import { KeyboardMappingProvider } from "../state/keyboardMappingStore";
import { fixtureState } from "./fixtureState";
import { PreviewShell } from "./PreviewShell";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <KeyboardMappingProvider initial={fixtureState(window.location.search)}>
      <PreviewShell />
    </KeyboardMappingProvider>
  </StrictMode>,
);
