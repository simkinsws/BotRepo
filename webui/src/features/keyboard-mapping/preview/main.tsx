/* PREVIEW ONLY entry (keyboard-mapping-preview.html, served by vite.keyboard-mapping.config.ts). It imports the
   production base stylesheet read-only so the base matches the app, and renders the one-page editor (or the wizard's
   Keys step) inside the fixture shell, in the state named by ?state= (fixtures.ts), over a mock backend. Nothing in
   index.html or src/App.tsx imports this. */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../../../index.css";
import { KeysPageProvider } from "../state/keysPageStore";
import { previewFixture } from "./fixtures";
import { createMockBackend } from "./mockData";
import { PreviewShell, previewModes } from "./PreviewShell";

const fixture = previewFixture(window.location.search);
previewModes.save = fixture.save;
previewModes.file = fixture.file;
const backend = createMockBackend({ save: () => previewModes.save, file: () => previewModes.file, page: () => fixture.state.page }, fixture.state.saved);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <KeysPageProvider initial={fixture.state} backend={backend}>
      <PreviewShell fixture={fixture} />
    </KeysPageProvider>
  </StrictMode>,
);
