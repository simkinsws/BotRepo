/* Test helper (not a test): the bridge client (src/bridge/client.ts) installs its entry points on `window` when it is
   imported. The render cases run in Node (react-dom/server), so they import this first. */
const g = globalThis as unknown as { window?: unknown };
// the design-system Dialog (the Keys step's unsaved-keys question) registers window listeners when it is imported
if (!g.window) g.window = { location: { search: "" }, innerWidth: 1280, innerHeight: 800, addEventListener: () => {}, removeEventListener: () => {} };
export {};
