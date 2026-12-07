# webui - the MS Farm Bot user interface (React)

The V1 product UI. The Python app hosts the built page in Qt WebEngine (`msbot/ui`). The page shows the bot's state
and sends commands; the app decides what is allowed. No safety decision is made in the page.

## Provenance
Imported on 2026-12-07 from the prototype repository `C:/GIT/msbot_react_proto` at commit **aca807f**
("Settings: R-B8 diagnostics on/off + state"). It uses React 18, TypeScript, Vite 6, Tailwind CSS 4, Radix primitives
and lucide icons. The dependencies and the lockfile are the prototype's; only the package name changed.
`node_modules` was copied from the prototype, so no network install was needed. `npm ci` installs the same versions.

Changes from the prototype:
- `src/App.tsx` (867 lines) and `src/screens.tsx` (495 lines) are split into `src/bridge/`, `src/components/` and
  `src/screens/` (see Layout).
- Removed from the product build:
  - the read-only preview mode and its "Practice controls" badge, the `ReadOnly` context and the `safe` prop;
  - the R3 "Practice only" restriction in the page. All three modes can be selected and started; the app accepts or
    refuses, and a refusal shows the app's reason;
  - the mock dashboard states, the `?state=` switcher and the sample minimap picture (`public/`);
  - the Mini view's "back to full window" button, which did nothing;
  - `window.confirm`. The page's own confirmations now use the same modal as the app's prompts.
- Not taken over: `dist/`, `dist-qt/`, `screenshots/`, `tools/`, `docs/`. They stay in the prototype repository.

## Build and checks
```
npm run build      # tsc type check + vite build into ../msbot/ui/web (emptied first) + THIRD_PARTY_NOTICES.txt
npm run typecheck  # tsc only
npm test           # logic tests: node --test (Node's own type stripping; no extra packages)
npm run notices    # only the third-party notices file
npm run dev        # vite dev server (the page waits for the app's pushes)
```
The build output `msbot/ui/web/` (`index.html`, `assets/`, `THIRD_PARTY_NOTICES.txt`) uses relative paths and is
generated, never committed. `.gitignore` excludes it, `webui/node_modules/` and `webui/*.tsbuildinfo`.

`THIRD_PARTY_NOTICES.txt` comes from `scripts/third-party-notices.mjs`. It lists:
- the runtime dependency closure of `package.json` (a superset of what the bundle keeps);
- tailwindcss, whose generated CSS is in the bundle.

For each package it gives the name, version, licence id and licence text from `node_modules`. The build fails if:
- a package is missing;
- a licence is not on the permissive allowlist;
- a licence text is missing.

One package without a licence file, react-remove-scroll-bar (MIT), gets the standard MIT text with its
package.json author. The file says so.

The Vite module-preload helper is switched off, so no Vite code ships in the bundle.

## Layout
- `src/bridge/`: the typed client.
  - `types.ts`: the contract.
  - `core.ts`: the channel hub, and the command sender with reply correlation.
  - `contract.ts`: payload checks.
  - `prompts.ts`: the prompt queue and its focus rules.
  - `toasts.ts`.
  - `client.ts`: the window entry points, `send`, `subscribe`, `act`, `answerPrompt`, `confirmLocal`.
  - `hooks.ts`: the React hooks.
  - `index.ts`: re-exports all of it.
- `src/components/`:
  - shared UI: `ui/*`, `common.tsx`, `status.tsx`, `controls.tsx` (bot controls, emergency stop, F12 notice);
  - `PromptHost.tsx`, the modal;
  - `Toaster.tsx`.
- `src/screens/`: one file per screen:
  - `dashboard.tsx`, the Full and Compact layouts, with `dashboard-model.ts`;
  - `mini.tsx`;
  - `chooser.tsx`;
  - `farming`, `monsters`, `maps`, `alerts`, `logs`, `diagnostics`, `settings`;
  - `index.tsx`, the navigation and screen registry.
- `src/screens/calibration/` (owned by the calibration / monster wizard work):
  - if `index.tsx` exists, its default export is mounted once at the app root, in both phases;
  - it subscribes to its own channels (`subscribe("calib", cb)`);
  - while a prompt is open it is made inert like the rest of the page;
  - it should leave the emergency stop visible.

## Bridge contract v1 (the Python side uses the same names)
Python to page, through `runJavaScript`:
- `window.__msbotPush(channel, payload)`: generic. Unknown channels are kept for `subscribe()` and otherwise ignored.
- `"app"`:
  ```
  {phase: "choose_map"|"main", title, version, lab, release,
   maps: [{id, name, region, draft, picture (data URI or null), detected}],
   current_map}
  ```
  `current_map` is a map id. An object with an `id` is reduced to that id.
  - `"choose_map"` shows the map chooser. Choosing sends `map.choose`.
  - `"main"` shows the main UI, with Change map (`map.change`).
  - Going back to `"choose_map"` forgets the open map's status, pages and pictures.
- `"prompt"`:
  ```
  {id, kind: "info"|"warning"|"error"|"confirm"|"choice"|"text", title, text,
   buttons: [{key, label, role: "primary"|"secondary"|"destructive"|"cancel"}],
   default_key, input: null|{label, value, max_len}, timeout_s}
  ```
  Text is shown as plain text, never as HTML.
- `"prompt_closed"`: `{id, state}`. It removes the prompt wherever it is in the queue.
- `"notify"`: `{level: "info"|"success"|"warning"|"error", title, text}`, shown as a toast.
- Unchanged: `window.__msbotSnapshot`, `__msbotMap`, `__msbotPages`, `__msbotReply`, `__msbotCatalogMap`,
  `__msbotLogHistory`. `window.__msbotPaint` records latency for measurements.

Page to Python: one console line `MSBOT_CMD {"id": n, "cmd": "...", "args": {...}}` per command. The reply comes back
through `__msbotReply({id, cmd, ok, detail})`. With no reply within 3 s, the command counts as not done.
- New commands:
  - `prompt.answer {id, key: string|null, text?}`;
  - `map.choose {id}`;
  - `map.change {}`;
  - `app.quit {}`.
- Existing commands:
  - `farm.start`, `farm.stop`, `farm.save`, `setup.save`;
  - `estop.trigger`, `estop.reset`;
  - `settings.set {name, value}`;
  - `capture.connect`, `capture.disconnect`, `capture.config`;
  - `edges.set {side}`, `edges.clear`;
  - `logs.copy`, `logs.export`, `logs.history`;
  - `alerts.copy_channel`, `alerts.new_channel`, `alerts.set_channel`, `alerts.test`;
  - `map.preview {id}`;
  - `diag.copy`;
  - `ui.show {page}` (the page offers it in the lab only);
  - `ui.open_dialog {name}`, which still opens the native dialogs.

Prompt rules (`src/components/PromptHost.tsx`, `src/bridge/prompts.ts`):
- Display:
  - one modal at a time, queued in arrival order;
  - the rest of the page is inert;
  - focus is trapped in the dialog.
- Answering:
  - an answer needs a click, or Enter on a focused button;
  - Space, Enter in the text field, a held (repeating) key and anything in the first 400 ms do nothing;
  - Escape and the close button answer with the cancel button's key, or `null`. The backdrop does nothing.
- First focus:
  - never a destructive button;
  - in a confirm, never the primary (starting) button;
  - otherwise the `default_key` button.
- Nothing is ever answered automatically. A `timeout_s` only shows a countdown, and the app closes the prompt.
- A refused answer stays open with the app's reason. The emergency stop stays clickable below the modal.

Refused commands (`ok: false`) show the app's `detail`, either next to the button or as a toast.

## Visual checks without the app
The product build has no demo data. To look at a screen:
1. Build.
2. Copy `msbot/ui/web` to a scratch folder.
3. Add a page script that calls the entry points after `load`, for example
   `window.__msbotPush("app", {...})` and `window.__msbotSnapshot({...})`.
4. Open it in a browser. Headless Edge needs `--allow-file-access-from-files` for module scripts from `file://`.

Never commit screenshots.
