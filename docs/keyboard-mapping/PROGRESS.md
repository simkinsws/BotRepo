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
- The committed 01 / 02 are recaptured from the fixed code when the resource rule allows.

## Waiting
- Rendering: `f13c_logs/REGRESSION_STATUS.txt` read RUNNING at every check so far, so no server was started and no
  screenshot was taken by this agent (resource rule).

## Next
1. Keyboard checkpoint screenshots 01 / 02, comparison, commit.
2. Screenshots 03-08, comparison against the references, fixes.
3. Responsive matrix (scratch folder, not committed).
4. `npm test` and `npm run build` once; confirm only new paths changed.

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
