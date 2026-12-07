# Keyboard Mapping UI prototype: progress

Branch `ui/keyboard-mapping-redesign` (base 09a87dd; spec and references at 6b0cc71). Future internal 0.1.2 update,
separate from the active 0.1.1 milestone. New files only; nothing in the production build imports the module.

## Done
- Read the spec, the eight references and the existing webui.

## Next
1. Pure logic (layout, catalog, fixtures, validation, selectors, image checks, reducer) and node tests.
2. Tokens, primitives and CSS.
3. Page, tabs, preview shell, preview Vite config and HTML entry.
4. The four tabs.
5. Screenshots, comparison against the references, fixes.

## Decisions and deviations (kept up to date)
- Heading and tabs span the full content width on every tab (spec 7.1: the Action Bindings panel aligns with the top of
  the keyboard content). Several references put the right column beside the heading; the spec wins.
