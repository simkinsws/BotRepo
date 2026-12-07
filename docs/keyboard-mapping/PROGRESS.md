# Keyboard Mapping UI prototype: progress

Branch `ui/keyboard-mapping-redesign` (base 09a87dd; spec and references at 6b0cc71). Future internal 0.1.2 update,
separate from the active 0.1.1 milestone. New files only; nothing in the production build imports the module.

## Done
- Pure logic: 104-key layout, action catalog, fixtures, validation, selectors, image checks, reducer (3030e70).
- Tokens, primitives, scoped CSS, page, tabs, preview shell, preview Vite config and HTML entry (3030e70).
- Tab 1 Keyboard (3030e70); tab 2 Actions & Bindings (736b285); tab 3 Profiles and the profile dialogs (ed2267f);
  tab 4 Import / Scan and the Edit Item dialog (2393619); fixture tests (83096f2).
- Node tests: 29 / 29 pass (`node --test tests/keyboard-mapping-*.test.ts`). `npm run typecheck` passes.

## Early Keyboard checkpoint
- The coordinator captured 01 / 02 at 3030e70-era code (scratch `km_checkpoint/`, not committed) and listed the
  differences. Fixed in c0b02a5 without rendering: the hotbar card head did not span the card, so the ten slots wrapped
  into a 3-wide column (now one row of ten that shares the card width, help box on the right); nav and keypad legends
  were cut off ("Scro", "PgU", "Ente": long legends now use the small label size); the import card now has a second
  button (Review Demo Items, labelled demonstration, no recognition); the compact inspector shows the five categories in
  one row with short names; key icons are larger and the board card padding is smaller. Preview shell: the sidebar no
  longer truncates "Keyboard Mapping" or the product name.
- 01 / 02 recaptured from the fixed code (fdbf13b): one-row hotbar with the tip box, full legends, the two-button
  import card, five inspector columns in compact.

## Screenshots
- Server: my own start failed ("Port 5179 is already in use"). The server already listening on 5179 served this
  worktree's current files (checked by fetching two changed source files), so the captures use it. No process listing.
- 01-05 committed (fdbf13b, 526d563). Fixes made while comparing: key padding; Actions & Bindings search and category
  chips on one row; compact rows keep the description, and small buttons stay small in compact; profile card state
  badges wrap under the name instead of truncating it (library kept at the spec's 250px).
- Resource-rule slip: the 05 desktop recapture (17:2x) ran in the same tool batch as the status read, and that read
  returned RUNNING. One headless Edge capture against the already-running server, no server start or build. Rendering
  stopped at once and resumed only after a background check read IDLE; since then the status is read on its own
  before every capture.
- 06-08 committed after IDLE. Fixes: Step 2 item states are icon chips with a legend of the states present (the word
  badges were cut to "Confirm" / "Unknow" at ten slots per row, and shrinking them below 11px would break spec 4.7);
  the footer note wraps its own text so the compact footer buttons stay on one row; the compact Step 1 hint keeps its
  icon on the text line.

## Responsive matrix
- Every tab at 1920x1080, 1280x800, 1200x800, 1100x800, 900x700, 900x600 and 760x600 (1440x900 and 1000x800 are the
  eight screenshots), plus 1000x800 with the sidebar collapsed and 125 % scaling (1152x720 at device scale 1.25).
  Captures in the scratch folder `km_matrix/`, not committed. Status file read IDLE on its own before every batch.
- Fixes from the matrix:
  - mini keyboard legends were cut off ("Backspa", "Mer"): the mini previews use "Bksp" and "☰" (full names stay in
    the tooltip), and the Actions & Bindings side column keeps 320px at every desktop width;
  - 1100-1279: the action rows get the full card width (the category header moves above its rows); the inspector
    hides the "Edit Mode" text (the switch keeps its accessible name) and uses the short action names;
  - 1280: the bindings footer buttons share the row instead of overlapping the note;
  - 1100: the Step 1 demonstration bar scales its ten slots to the card;
  - the preview sidebar's width transition is removed (captures caught it half-way, cutting "Keyboard Mapping");
  - below 900: the action description gives way first; a conflict text moves under its row.
- Accepted as is: at 1100x800 the bindings footer puts "Validate Bindings" on a second row.
- 03-08 recaptured after these fixes.

## Final checks (at 0fc21c2, status file IDLE before each)
- `npm run typecheck`: passes. `npm test` (whole webui suite, once): 78 tests, 78 pass, 0 fail (the module's 29 among
  them). `npm run build` (once): 1,692 modules, passes; the built CSS and JS contain no `km-root` or "Validate
  Bindings", so nothing of the module is in the production bundle. The build output (`msbot/ui/web/`) is ignored by Git.
- `git diff --name-status 6b0cc71..HEAD`: 56 files, every one added (A), all under `webui/src/features/keyboard-mapping/`,
  `webui/tests/keyboard-mapping*`, `webui/keyboard-mapping-preview.html`, `webui/vite.keyboard-mapping.config.ts` and
  `docs/keyboard-mapping/`. Working tree clean.

## Next
- Delivered for review. Deferred: see the decisions below and the final report.

## Decisions and deviations (kept up to date)
- Heading and tabs span the full content width on every tab (spec 7.1: the Action Bindings panel aligns with the top of
  the keyboard content). Several references put the right column beside the heading; the spec wins.
- Reference controls without a real function are omitted or disabled with "Not available in this prototype":
  Profiles: Client Type, Map Category, Auto backup, Safe mode, Use overlay, Archive, Quick Compare and the "Last
  updated / Created by / Linked route" box are omitted; "Apply to Current Session" is disabled. Import: OCR, cooldown
  detection, numeric-key preference and the confidence slider are omitted; one "Automatic recognition" row is shown
  disabled with its reason.
- Profiles library filters are All / Editable / System (the references' Favorites / Recent have no data behind them).
- Version History is a labelled fixture ("Fixture" badge, "Fixture entry 1-3", no dates or revision numbers).
- Import: no recognition engine. Loading an image shows the demonstration items with "Demo result — manual review
  required."; the demonstration image is an original HTML illustration labelled "Demonstration image — not a
  screenshot". No confidence percentages anywhere.
