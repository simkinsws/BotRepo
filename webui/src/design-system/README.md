# Design system (DS1)

One token source, one set of shared React components and one shared component stylesheet for the web UI. It extends
`src/components/ui` (no third system). Adoption is incremental (user decision U1): a screen uses the design system only
inside a `<DsScope>`; every other screen keeps its current markup and styles, unchanged.

| File | Content |
|---|---|
| `tokens.css` | The ONE token source. Every name starts with `--ds-`; declared at `:root` (portals see them). |
| `base.css` | `.ds-root` base: font, colour, box sizing (Tailwind's `base` cascade layer), the one focus ring, scrollbars, reduced motion, keyframes (unlayered). |
| `components.css` | The shared component styles, in Tailwind's `components` cascade layer. Every selector is scoped (`.ds-root …` or a `.ds-*` class). |
| `breakpoints.ts` | The breakpoints as numbers and media strings (CSS cannot read variables in `@media`). |
| `../components/ui/ds-scope.tsx` | `DsScope`: the opt-in boundary and the ONLY importer of the three stylesheets. |
| `../components/ui/*.tsx` | The components. Outside a `DsScope` each renders exactly its legacy markup. |
| `showcase/`, `../../design-system.html`, `../../vite.design-system.config.ts` | The development-only showcase. |

Showcase: `npx vite --config vite.design-system.config.ts` in `webui/`, then open
`http://127.0.0.1:5183/design-system.html`. Development only: `vite.config.ts` (the production build) and `index.html`
never reach it.

## Opt-in and isolation rules

- `<DsScope>` renders `<div class="ds-root">`, switches the components inside it to their design-system markup and runs
  the ONE tooltip layer (`tooltips={false}` when an outer layer already covers it; a nested `DsScope` reuses the outer
  one).
- Outside a `DsScope` a component renders its legacy markup byte for byte (checked by `tests/design-system.test.ts`
  against `tests/design-system/legacy-golden.json`). New props are optional; a design-system value falls back to the
  nearest legacy one (for example `variant="warning"` renders the legacy `default`).
- Only `ds-scope.tsx` imports the stylesheets, so a screen without a `DsScope` gets neither the styles nor the markup.
- Portalled content (select lists) carries the `ds-root` class and `data-ds-portal`.
- A host element outside the scope (for example a `headerSlot` portal target) must itself be inside a `DsScope` for the
  tooltips and the base styles to apply.
- Tailwind stays for layout inside a scope (flex, grid, gaps). Visual values come from the tokens.
- Cascade layers: the shared component styles are in Tailwind's `components` layer and the scope's element defaults in
  `base` (the order is declared at the top of `tokens.css`), so a Tailwind utility on a shared component wins (a
  padding class on a `Card`). Element defaults use `:where(.ds-root)` (no specificity), so each component class sets its
  own font and colour. A feature's own stylesheet is unlayered and overrides a component in every state: scope such an
  override to the state it means (for example `:not(:hover)`, as the Keyboard Mapping module does).

## Tokens

| Group | Names | Notes |
|---|---|---|
| Base colours | `--ds-bg-*`, `--ds-surface-*`, `--ds-border-*` | app, sidebar, header, card, elevated, input, hover, well |
| Text | `--ds-text-primary / secondary / muted / faint / placeholder / control / on-accent` | on a card: 16.8, 10.8, 7.4, 3.4 (faint: decoration only), 6.2 : 1 |
| Accent | `--ds-accent*`, `--ds-accent-fill`, `--ds-accent-fill-nav`, `--ds-accent-rim`, `--ds-glow-accent-*` | ONE accent surface: dark violet glass with a 1px luminous rim `--ds-accent-rim` (`#E992FB`) and a 3px top lip, on the primary button, the active tab and (one step darker, `--ds-accent-fill-nav`) the active navigation item; `--ds-accent-light` stays the accent icon / text / selection colour |
| Semantic | `--ds-info*`, `--ds-blue*`, `--ds-success*`, `--ds-warning*`, `--ds-danger*`, `--ds-conflict*`, `--ds-error-text` | red is reserved for conflicts, errors, danger and emergency (U4) |
| Stale (U3) | `--ds-stale`, `--ds-stale-rgb` | neutral grey (7.4 : 1), always with the word "Stale" and / or a clock icon |
| Categories | `--ds-cat-movement / combat / potions / skills / app / unassigned / reserved` (+ `-rgb`) | Combat is coral `#FF7F50` (U4), never the danger red; `[data-cat]` sets `--ds-cat` / `--ds-cat-rgb` and the derived `--ds-cat-rim` (the lit rim of an assigned keycap, `color-mix()`) and `--ds-cat-*` surfaces |
| Disabled | `--ds-disabled-bg / border / fg` | one neutral set, no opacity; label 5.3 : 1 |
| Focus | `--ds-focus-ring`, `--ds-focus-offset` | 2px `#C084FC`, offset 2px; 6.9 : 1 on a card |
| Surfaces | `--ds-card-*`, `--ds-inset-*`, `--ds-popover-*`, `--ds-well-shadow`, `--ds-sticky-*`, `--ds-backdrop`, `--ds-*-shadow` | three depths: card, inset, popover; a card has a lighter top edge (`--ds-card-border-top`) |
| Shell | `--ds-ambient-bg`, `--ds-sidebar-bg`, `--ds-sidebar-edge`, `--ds-header-bg`, `--ds-panel-*` | localized static light behind the cards (a top-centre haze, purple at the upper right, small corner pools); the header lets it through; `--ds-panel-*` is the rounded content surface behind a page's heading, tabs and body |
| Controls | `--ds-btn-*`, `--ds-tab-*`, `--ds-switch-*`, `--ds-check-*`, `--ds-tooltip-bg`, `--ds-scroll-*`, `--ds-border-control*` | a secondary control has a lavender perimeter (`--ds-border-control`; a large one `--ds-border-control-strong`); an inactive tab `--ds-tab-border` |
| Sizes | `--ds-control-sm / md / lg` (30 / 38 / 42; compact 28 / 34 / 34), `--ds-btn-pad-*`, `--ds-tab-h`, `--ds-nav-h` | one height per size |
| Radii | `--ds-radius-xs … 2xl`, `-pill`, `-round`, `-key`, `-tag`, `-control-sm` | |
| Type | `--ds-font-family`, `--ds-font-mono`, `--ds-fw-*`, `--ds-lh-*`, roles `--ds-fs-page-title / card-title / section / text / tab / button / desc / key / key-glyph / meta / stat`, scale `--ds-fs-xs … display` | 11px minimum; `--ds-fs-tiny` (10px) only at the four places below |
| Icons, spacing | `--ds-icon-xs … 2xl`, `--ds-icon-stroke`, `--ds-icon-glow`, `--ds-space-1 … 8`, `--ds-gap`, `--ds-card-pad` | `--ds-icon-glow`: a card header icon's soft light in its own colour (`color-mix()`, decoration only) |
| Motion | `--ds-dur-fast / base / slow`, `--ds-ease`, `--ds-dur-none` | reduced motion uses `--ds-dur-none` |
| Layers | `--ds-z-*` | see the layer scale |
| Feature | `--ds-km-*` | Keyboard Mapping only (keycaps, pills, chips, slots, stat tiles, capture, demo art) |

Two derived tokens (`--ds-cat-rim`, `--ds-icon-glow`) use CSS `color-mix()`, which needs Chromium 111 or later (Qt WebEngine 6.6 or later).

### Text over the glow

`--ds-sidebar-bg` (the navigation rail: the wizard's `.ob-rail` and the preview sidebar) and the accent lip
(`--ds-accent-sheen-lip`, `--ds-accent-sheen-h` tall at the top edge) lighten what is behind text. Their strength is bounded by the text they
carry: every text on them keeps at least 4.5 : 1 against the rendered background's LIGHTEST pixel under its box, measured
at 1440x900, 1280x720 and 1000x640 (the impact harness, `poc_out/ds_polish_impact_2026-12-09/after_fix/`). Primary
buttons, tabs and navigation items are also measured on hover. The accent controls carry the lip reflection
`--ds-accent-sheen-lip` only along their top edge (`--ds-accent-sheen-h`), never behind the label, and their hover lights
the rim and glow, never the fill. Do not place text over the glow centre (75 % of the rail height) or
raise a glow or sheen without re-measuring that contrast; a token-pair ratio is not enough.

## Components

| Component | Props (design system) | Notes |
|---|---|---|
| `DsScope` | `tooltips?`, any div attribute | the boundary; forwards its ref to the `.ds-root` div |
| `Button` | `variant` primary / secondary (= legacy default) / success / warning / danger / info / ghost; `size` sm / md / lg; `icon`; `tip` | disabled with a `tip`: ONE focusable button (`aria-disabled`, the click never runs the action, the reason linked with `aria-describedby`; the same element as when enabled, so the focus stays). A `tip` that adds to the name is its description |
| `IconButton` | `icon`, `label` (accessible name, default tooltip), `tip`, `variant`, `size` | square, one height per size |
| `Card` | `variant` card / inset; `as` div / section / aside / article | depth 1 and 2 |
| `CardHeader` | `icon`, `iconTone` (accent, info, success, warning, danger, secondary, primary), `title`, `description`, `actions`, `id`, `titleExtra`, `level` 2 / 3 | |
| `Input`, `Textarea`, `SearchInput` | native attributes | `SearchInput`'s `className` goes to the wrapping label |
| `Field` | `label`, `required`, `error`, `hint`, `htmlFor` | error replaces the hint (`role="alert"`) |
| `SelectInput` | `value`, `onChange`, `options` (`value`, `label`, `disabled`), `label`, `icon`, `id`, `disabled`, `placeholder` | Radix Select; `""` is a valid option value; the list uses the in-dialog layer inside a `Dialog` |
| `Select*` parts | Radix parts | for custom lists |
| `Tabs` | `items` (`id`, `label`, `icon`), `value`, `onChange`, `label`, `idPrefix` | roving focus (Left / Right / Home / End); panel ids from `panelDomId` / `tabDomId` |
| `Switch`, `Checkbox` | Radix props | give `aria-label` or a wrapping label |
| `Badge` | `tone` neutral / accent / info / success / warning / danger / stale (legacy info / ok / warn / bad); `size` sm / md; `icon`; `tip` | stale always shows a clock unless `icon` replaces it (U3) |
| `StatusBadge` | as `Badge` | a default icon per tone (stale: a clock) |
| `tip(text)` / `TooltipLayer` | `tip` returns the `data-ds-tip` attribute | hover and keyboard focus; one layer per scope |
| `Dialog` | `title`, `description`, `onClose`, `footer`, `size` sm / md / lg, `initialFocus`, `closeLabel` | see the safety rules |
| `ConfirmDialog` | `title`, `description`, `confirmLabel`, `cancelLabel`, `onConfirm`, `onCancel`, `destructive`, `confirmVariant`, `confirmIcon`, `confirmDisabled`, `confirmTip`, `size` | Cancel first; a held Enter / Space does not confirm. NOT for safety prompts (see the dialog rules) |
| `AlertBanner` | `tone` danger (default) / warning / info / accent; `icon` | never colour alone: an icon and words |
| `StickyActionBar` | `note`, `fill` | sticky at the bottom of its scrolling panel; the note is dropped in short compact windows |
| `NavItem` | `icon`, `label`, `active`, `collapsed`, `disabled`, `href`, `onClick`, `tip` | a link when `href` is given and it is not disabled, else a button (`aria-current` on the active one); disabled: `aria-disabled`, focusable, never runs `onClick` or navigates; collapsed: icon only, label as name and tooltip |
| `ToastStack` | `items` (`id`, `kind` success / warning / error / info, `text`), `onDismiss` | 5 s (error 7 s); below dialogs, so a dialog shows its own results in a status line (`role="status"`) |

Planned for DS2 (not built, no user yet): `ProgressBar`, `EmptyState`, `LoadingState`, a shared chip / filter chip.

## Usage

```tsx
import { DsScope } from "@/components/ui/ds-scope";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/dialog";

<DsScope className="my-page">
  <Card as="section" aria-labelledby="t">
    <CardHeader id="t" icon={Layers} title="Profiles" actions={<Button size="sm" icon={Plus}>New</Button>} />
    <Button variant="danger" icon={Trash2} disabled={!canDelete} tip={canDelete ? null : "The active profile cannot be deleted."}
      onClick={() => setAsk(true)}>Delete</Button>
  </Card>
  {ask && <ConfirmDialog title="Delete the profile?" destructive confirmLabel="Delete" onConfirm={del} onCancel={() => setAsk(false)} />}
</DsScope>
```

## Migrating a screen (DS2 onward)

1. Wrap the screen in a `DsScope` (one per page; a page that is portalled into a host gets `tooltips={false}` if the host
   already has a layer).
2. Replace private buttons, cards, inputs, selects, tabs, switches, checkboxes, badges, banners, dialogs, toasts,
   tooltips and navigation items with the shared ones. Delete the private copies.
3. Keep only feature-specific parts in the feature (for Keyboard Mapping: the board and keys, pills, chips, the hotbar,
   stat tiles, the key menu, the capture area, the drop zone).
4. Move every visual value to a token. A value that only the feature needs gets a `--ds-<feature>-*` token in
   `tokens.css`.
5. Check the legacy identity test, the literal guard and the screen's screenshots (before / after, intended differences
   listed).

## Layer scale

| Token | Value | Use |
|---|---|---|
| `--ds-z-below` | -1 | decoration behind content (sheens, glows) |
| `--ds-z-raised` | 1 | a raised element in its card |
| `--ds-z-sticky` | 10 | sticky action bars |
| `--ds-z-menu` | 20 | menus and select lists on the page |
| `--ds-z-tooltip` | 30 | page tooltips |
| `--ds-z-toast` | 40 | toasts |
| `--ds-z-dialog` | 50 | dialogs and their backdrop |
| `--ds-z-dialog-popover` | 60 | select lists and tooltips of controls inside the topmost dialog |

While a dialog is open, page tooltips are not shown and toasts stay under the backdrop.

## Dialog rules (Dialog, ConfirmDialog)

- A click outside never dismisses a dialog (there is no option for it). Escape is cancel.
- Focus moves into the dialog, is trapped there (Tab cycle and a focus guard) and returns to the opener on close.
- The first focus is never a destructive or starting action (primary, success, warning and danger buttons are skipped)
  nor a disabled one; a `ConfirmDialog` focuses Cancel.
- A held key never activates a control of any `Dialog` (footer buttons, the close button, switches, selects): an
  auto-repeated Enter or Space, or an Enter / Space that was already down when the dialog opened, until it is released.
  A fresh press works. Text entry keeps its keys (Enter in a textarea, Space in a text field).
- Only the topmost dialog reacts to keys, and only to keys typed inside it.
- The application's `PromptHost` (the engine's prompts) is a separate component and is not changed by DS1.

**These are NOT PromptHost's rules.** `Dialog` and `ConfirmDialog` do not have: the 400 ms arming of the answers;
"Space never answers"; an inert page behind the dialog (they rely on `aria-modal` and the focus guard); ignoring a
repeated Escape (a held Escape can close a nested dialog and then its parent); recovering the focus when the focused
button becomes disabled; one prompt at a time (a queue). So **safety prompts (Start, Reset, account, emergency-related)
stay on PromptHost** until `ConfirmDialog` has those rules and their tests (DS2 prerequisite 1 below).

## Focus

Every interactive element shows the one focus outline, `--ds-focus-ring` from `base.css`, on keyboard focus. One
exception, checked by the test: a control that covers its whole card (the profile card's select button) moves the
outline to the card with `:has(...:focus-visible)`. The items of the Keyboard Mapping key menu show that outline (inset) on
keyboard focus, distinct from their hover fill. Select-list items show both the highlight and the outline.

## Tailwind scanning

Tailwind's automatic source detection reads every text file of `webui/` (not the stylesheets), this folder and `tests/`
included, and the production stylesheet is built from what it finds. A word in a comment, a string or this README that
is also a utility name no production screen uses yet adds an unused rule to the production stylesheet. Keep such words
out of new text (DS1 does: the production CSS has the same rules as at the base), or compare the production CSS with
the base after a change.

## Breakpoints

Width 1279 (condensed), 1099 (compact), 899 (narrow); height 760 and 640 (`breakpoints.ts`). Only these values appear in
`@media` rules (checked by the test). Compact windows lower the type roles and the control heights (md and lg are both
34px there, as in the accepted compact screenshots).

## 10px exceptions

11px is the minimum text size. `--ds-fs-tiny` (10px) is allowed only where 11px would be cut off, at these four places of
the Keyboard Mapping board (container queries on the board width, `keyboardMapping.components.css`):

| Key | Where | Board width |
|---|---|---|
| Home (label) | full board | < 834px |
| PrintScreen (sub-legend SysRq) | full board | < 803px |
| Pause (label) | full board | < 797px |
| F10 (label) | mini board | < 294px |

## Do / don't

| Do | Don't |
|---|---|
| Use a token for every colour, gradient, shadow, radius, font size, duration and layer | Write a literal value outside `tokens.css` (the test has a short allowlist with a reason per entry) |
| Use `Button` variants for meaning: danger for destructive, success / primary for starting | Use red for anything but conflicts, errors, danger and emergency (Combat is coral) |
| Show status as tone + icon + words; stale as grey + clock + "Stale" | Use colour alone, or opacity for disabled controls |
| Give a disabled control a `tip` with the reason | Truncate a safety label (Emergency Stop): it wraps instead |
| Use `ConfirmDialog` for a destructive confirmation of a screen (safety prompts stay on PromptHost) | Close a confirmation on an outside click or focus its confirm button first |
| Keep layout in Tailwind or the feature's stylesheet | Restyle a production screen without a `DsScope` and its own review |

## DS2 prerequisites

1. **ConfirmDialog for safety prompts.** Before any safety prompt (Start, Reset, account, emergency-related) moves from
   PromptHost to `ConfirmDialog`, it needs PromptHost's missing rules (see the dialog rules), each with a test: 400 ms
   arming, Space never answers, an inert page, a repeated Escape ignored, the focus recovered after a disabled button,
   one prompt at a time.
2. **The layer contract with PromptHost** (documented here; PromptHost is not changed by DS1):
   - a design-system dialog (layer 50) ties PromptHost (`z-50`): when both are open, the later one in the document
     paints on top;
   - the in-dialog popover layer (60) of a design-system dialog would draw over an engine prompt;
   - a dialog that is not portalled depends on its host's stacking context (an ancestor with its own z-index, transform
     or isolation can put it under PromptHost or under page content);
   - a nested dialog must mount after its parent (a later commit): mounted in the same commit, the child registers
     first and the parent counts as the topmost dialog.

## Known limits (documented, not changed in DS1)

- Unsaved changes, opened from the profile select: the first focus is the dialog's Close button rather than Cancel
  (QA F5, review m3). Safe: Close is the same as Cancel, never Discard.
- The module's accent surfaces use the ONE shared accent fill of the audit, a little lighter than in the accepted
  screenshots (QA F6). At a 760 px wide window the 150 px header profile select truncates "Default Profile" (the same
  width as at the base).
- The filter chips (`km-chip`) stay feature-specific (QA F7); a shared chip is planned for DS2.
- Test gaps (review m4): the legacy golden and the design-system markup checks are static markup (react-dom/server: no
  effects, events or portals); the literal guard's allowlist entry for `icons.tsx` covers that whole file (its SVG
  artwork); `esbuild` (used by the test helper) is a dependency of Vite, not one of ours.
- The compact Actions and Bindings sticky bar sits at the end of the page (QA F9; the same at the base).
