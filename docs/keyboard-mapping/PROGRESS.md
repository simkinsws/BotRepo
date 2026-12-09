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

## Polish pass (7457e16, 819e519, 6783d49; screenshots from 6783d49)
- One visual pass after the user approved the eight screenshots in principle. No layout redesign, no new function.
  - Ambient light: purple 0.20 -> 0.27 (bottom left) and 0.12 -> 0.17 (top), wider (34-35 % -> 40 %), plus a soft
    0.10 light at the bottom right (`--ambient-bg`).
  - Card depth: a layered surface with a faint purple light at the top left (`--card-bg`), an inner top highlight
    0.045 -> 0.07, an inner bottom shade and a two-step drop shadow (`--card-shadow`); tiles and stats get
    `--tile-shadow`.
  - Keycaps: a static upper-surface sheen (`--key-sheen`); assigned keys tint 0.20 -> 0.26 and glow 8px 0.20 ->
    11px 0.34, plus a soft inner category light.
  - Text: secondary #B5B9D0 -> #C2C6DB, muted #9096B2 -> #9EA4BF.
  - Conflict: keys, rows, pills, slots, banners, stat tiles and review rows are brighter, with a left bar or ring
    and a glow (`--conflict*`); the key warning badge is 13 -> 15px.
- Sizes: every label back to its spec 4.7 size (key legends, sub-legends, category pills, compact inspector pills
  and table labels 10 / 10.5 / 9px -> 11px). 10px remains only where 11px would be cut off (measured needs at 11px
  against a 1-unit key's room of (board - 24) / 22 - 8 px, or board / 15 - 4 px on a mini board):
  - Home: full board < 834px (needs 28.6px);
  - SysRq (PrtSc sub-legend): full board < 803px (27.2px);
  - Pause: full board < 797px (26.9px);
  - F10: mini board < 294px (15.3px), i.e. the 320px Bindings side column (viewports 1100 and wider).
  - At the screenshot sizes: 1440 has none; 1000 has Home and SysRq; the 03 mini board has F10.
- The navigation cluster and keypad move below a full board narrower than 780px (was 700px): at 701-771px Home is
  cut off even at 10px, and below 728px a key falls under the spec's 28px minimum. No screenshot size changes.
- 1100-1279: the action name column keeps 124px (was 110px), so "Show / Hide Overlay" (121px) is no longer cut off.
- Sticky footer at maximum scroll, 1920x1080 down to 760x600: the bar never covers a card (0 overlaps). Bindings:
  the last card ends 32px above the bar on desktop; in compact the bar belongs to the binding list's column and
  scrolls away with it before the summary cards, which stay reachable. Profiles and Import: the last card ends 12-16px
  above the bar. No horizontal overflow; every section reachable.
- Measured with a temporary in-page diagnostic in the preview entry (never committed, removed before the commits).
- Checks: `npm run typecheck` passes; module tests 29 / 29 pass. No build: nothing in the pass reaches it.
- All eight screenshots recaptured (the shared tokens change every view), same commands, sizes and URLs.

## Primary-button contrast (2026-12-09, owner: "fix the remaining small primary-button contrast issue")
- Cause: white labels sat on the accent fill's light upper half plus its sheen.
- Measured overnight: small buttons 4.09-4.27 : 1 at rest.
- Measured now [M]: worst pixel under each label box, headless Edge, wizard and preview at 1440x900, 1280x720,
  1000x640 and 1000x800. Primary labels were measured at rest and with `:hover` forced. Before the fix:
  - every primary button failed on hover (3.45-4.15), because hover brightened the fill under the label;
  - five normal-size preview labels also failed at rest (4.30-4.44).
- Fix (design system only):
  - every primary button carries the lip reflection `--ds-accent-sheen-lip` (renamed from `--ds-accent-sheen-nav`,
    same value);
  - hover lights the rim (`--ds-accent-rim-hover`) and the glow, not the fill. `--ds-hover-brightness` is removed;
    nothing else used it.
- After the fix: every primary label is >= 4.88 : 1 (small) and >= 5.16 : 1 (normal), at rest and on hover. The active
  navigation item is unchanged (4.62). No other text's background changed.
- The look moves toward the references: a dark fill with a bright rim and glow, and a thin top highlight.
- Screenshots in `implementation-2026-12-09/`: 01, 05, 07 and 08 recaptured; only their primary buttons differ. 02,
  03, 04 and 06 are pixel-identical.
  - The two before / after sheets show the earlier 1e25618 state.
- Legacy screens render legacy buttons outside a DsScope, so they are not affected [inference from code; not
  recaptured].
- Measurements and script: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/km_visual_2026-12-09/button_contrast/`.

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
- Polish pass (directed): secondary and muted text are one step brighter than spec 4.1 (#C2C6DB, #9EA4BF), and 10px
  legends remain only at the four measured places listed in the polish section.
- Profiles library filters are All / Editable / System (the references' Favorites / Recent have no data behind them).
- Version History is a labelled fixture ("Fixture" badge, "Fixture entry 1-3", no dates or revision numbers).
- Import: no recognition engine. Loading an image shows the demonstration items with "Demo result — manual review
  required."; the demonstration image is an original HTML illustration labelled "Demonstration image — not a
  screenshot". No confidence percentages anywhere.
