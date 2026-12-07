# MS Farm Bot — Keyboard Mapping Module

Complete UI/UX, Responsive Design and React Implementation Specification (supplied by the user, 2026-12-07; saved
verbatim by the lead)

Specification version: 1.0
Module: Keyboard Mapping
Implementation type: Isolated React UI prototype
Design direction: Premium dark gaming desktop application
Reference viewports: 1440×900 and 1000×800 CSS pixels
Minimum supported target width: 900px

Additional requirements from the user's approval message (2026-12-07):
- Visual fidelity is a primary acceptance criterion, not a secondary consideration.
- Implement all four tabs in both desktop and compact layouts.
- English only, LTR.
- Keep the implementation isolated and use mock data only.
- Commit completed work regularly because the worktree is located in a temporary directory.
- Do not modify the existing application shell, production configuration, engine or global styles.
- Do not simplify the specified design or replace it with generic components.
- Produce all eight actual implementation screenshots.
- Compare them individually against the supplied references and correct material visual discrepancies before reporting
  completion.
- Use focused frontend testing only.
- Avoid resource-intensive preview rendering during the milestone's CPU-sensitive final regression.
- Do not merge or package the new UI yet.
- Proceed independently within the approved scope. Stop only for genuine authorization blockers or material design
  ambiguities.

---

## 1. PRIMARY OBJECTIVE

Implement the Keyboard Mapping module based on the eight supplied visual references and this written specification.

The result must look like a professionally designed desktop gaming application, not a generic administrative dashboard or a collection of default HTML components.

The module must contain four complete internal pages:

1. Keyboard
2. Actions & Bindings
3. Profiles
4. Import / Scan

Every page must be fully responsive, visually consistent and functionally connected to the same isolated configuration state.

Do not implement only the first page and leave placeholders for the remaining tabs.

Do not interpret the screenshots loosely or simplify the design without approval.

The screenshots define the visual direction. This document defines the exact dimensions, interaction rules, supported functionality and responsive behavior.

Where the generated screenshots contain inconsistencies, this written specification takes precedence.

---

## 2. REFERENCE FILES

Use the following eight visual references (saved in `docs/keyboard-mapping/references/`):

- "01-keyboard-desktop.png"
- "02-keyboard-compact.png"
- "03-bindings-desktop.png"
- "04-bindings-compact.png"
- "05-profiles-desktop.png"
- "06-profiles-compact.png"
- "07-import-desktop.png"
- "08-import-compact.png"

Before implementing, inspect all eight images.

Use the desktop and compact references together. Do not implement two unrelated interfaces.

All layouts must derive from the same React components, CSS variables and responsive layout rules.

The references are visual concepts, not evidence that the depicted engine capabilities or licence tiers already exist.

Do not reproduce fake version numbers, Pro licence labels, fabricated recognition confidence values or unsupported controls.

---

## 3. IMPLEMENTATION BOUNDARIES

This module is initially an isolated UI prototype.

Do not modify:

- Smart Patrol engine.
- Input executor.
- Existing authorization mechanisms.
- Safety guards.
- Firebase authentication.
- Production configuration schemas.
- Existing profile persistence.
- Auto Update.
- Ongoing V1 integration.

Use isolated mock data and draft configuration state until production integration is explicitly approved.

Do not generate synthetic keyboard input.

Do not implement global keyboard hooks, automatic live game capture, automatic gameplay actions or anti-cheat interaction.

Keyboard capture in this prototype means only receiving an ordinary keyboard event while the application itself is focused and the user has explicitly opened a binding editor.

Screenshot import is local, manually initiated and intended for offline preview and review.

Do not implement actual game-specific screenshot recognition in this design milestone. Use clearly labelled demonstration fixtures where recognition results are necessary to demonstrate the interface.

Do not introduce new paid dependencies or dependencies with incompatible licences.

Reuse existing React libraries where possible.

---

## 4. GLOBAL DESIGN LANGUAGE

### 4.1 Color palette

Use CSS custom properties for every design token.

Do not scatter hardcoded colors throughout individual components.

```css
:root {
  --bg-app: #080A17;
  --bg-sidebar: #101122;
  --bg-header: #0D0F1F;

  --surface-card: #111426;
  --surface-elevated: #191C33;
  --surface-input: #0D1021;
  --surface-hover: #20243D;

  --border-default: #30344E;
  --border-subtle: #252940;
  --border-strong: #505575;

  --text-primary: #F4F5FC;
  --text-secondary: #B5B9D0;
  --text-muted: #9096B2;
  --text-disabled: #636982;

  --accent-purple: #A855F7;
  --accent-purple-light: #C084FC;
  --accent-purple-dark: #6D28D9;

  --accent-cyan: #22D3EE;
  --accent-blue: #438BFF;
  --accent-red: #FB526C;
  --accent-gold: #FBBF24;
  --accent-green: #2DE6A0;

  --danger: #FB526C;
  --warning: #FBBF24;
  --success: #2DE6A0;

  --radius-card: 12px;
  --radius-button: 8px;
  --radius-key: 6px;
  --radius-input: 8px;
  --radius-modal: 16px;

  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 24px;
  --space-8: 32px;
}
```

### 4.2 Application background

The application background should appear almost black, with subtle purple ambient lighting.

It must not be a uniform gray background.

```css
.app-shell {
  min-height: 100%;
  color: var(--text-primary);
  background:
    radial-gradient(
      ellipse at 0% 95%,
      rgba(109, 40, 217, 0.20),
      transparent 34%
    ),
    radial-gradient(
      ellipse at 78% 0%,
      rgba(88, 28, 135, 0.12),
      transparent 35%
    ),
    #080A17;
}
```

Purple lighting must remain subtle and must not reduce text readability.

Do not use animated background effects, particles or expensive blur effects.

### 4.3 Cards

Cards should have a slightly raised appearance, with a thin lavender-gray border and a subtle gradient.

```css
.ui-card {
  min-width: 0;
  padding: 16px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);

  background: linear-gradient(
    155deg,
    rgba(28, 30, 54, 0.96) 0%,
    rgba(16, 19, 37, 0.98) 50%,
    rgba(12, 15, 30, 0.98) 100%
  );

  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.045),
    0 5px 16px rgba(0, 0, 0, 0.22);
}
```

Card headers:

- Icon: 20–24px.
- Icon-to-title gap: 10px.
- Title size: 17px.
- Title weight: 600.
- Header bottom margin: 14px.
- Optional description: 12px, secondary text.

Do not add a large glow around every card. Glow is reserved for selected elements and meaningful states.

### 4.4 Primary buttons — glossy purple design

Primary buttons must have the premium illuminated appearance shown in the references.

Use a purple gradient combined with a transparent white highlight across the upper portion of the button. The highlight should create a slightly glossy, rounded, bubble-like appearance.

```css
.button-primary {
  position: relative;
  isolation: isolate;
  overflow: hidden;

  min-height: 38px;
  padding: 0 18px;
  border: 1px solid #C084FC;
  border-radius: 8px;

  color: #FFFFFF;
  background: linear-gradient(
    180deg,
    #A334F0 0%,
    #7925D0 48%,
    #4B168E 100%
  );

  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.35),
    inset 0 -2px 5px rgba(33, 4, 69, 0.45),
    0 0 12px rgba(168, 85, 247, 0.24);

  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition:
    box-shadow 140ms ease,
    filter 140ms ease,
    transform 100ms ease;
}

.button-primary::before {
  content: "";
  position: absolute;
  z-index: -1;
  inset: 1px 1px 48% 1px;
  border-radius: 6px 6px 3px 3px;

  background: linear-gradient(
    180deg,
    rgba(255, 255, 255, 0.22),
    rgba(255, 255, 255, 0.02)
  );

  pointer-events: none;
}

.button-primary:hover:not(:disabled) {
  filter: brightness(1.10);
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.42),
    0 0 16px rgba(168, 85, 247, 0.38);
}

.button-primary:active:not(:disabled) {
  transform: translateY(1px);
  filter: brightness(0.96);
}

.button-primary:disabled {
  opacity: 0.40;
  box-shadow: none;
  cursor: not-allowed;
}
```

Do not create excessively bright white reflections or cartoon-like effects.

The button must remain readable in every state.

### 4.5 Secondary buttons

```css
.button-secondary {
  min-height: 38px;
  padding: 0 16px;
  border: 1px solid #444966;
  border-radius: 8px;

  background: linear-gradient(
    180deg,
    #22263E,
    #14172B
  );

  color: #E7E9F5;

  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.09),
    0 2px 5px rgba(0, 0, 0, 0.18);
}

.button-secondary:hover:not(:disabled) {
  background: linear-gradient(
    180deg,
    #2E3350,
    #1D2138
  );

  border-color: #777DA2;
}
```

Additional variants:

- Danger: dark red gradient and red border.
- Preview: dark cyan gradient and cyan border.
- Ghost: transparent background with subtle border on hover.
- Icon-only: 36×36px with centered 18px icon.

Use a minimum 8px gap between an icon and button text.

### 4.6 Inputs and dropdowns

- Height: 36px desktop, 34px compact.
- Horizontal padding: 12px.
- Border radius: 8px.
- Font size: 13px.
- Background: "#0D1021".
- Border: "#3A3F59".
- Placeholder color: "#9096B2".
- Dropdown chevron: 14px.
- Focus border: "#A855F7".
- Focus glow: maximum 3px.
- Error border: "#FB526C".

```css
.ui-input {
  min-width: 0;
  height: 36px;
  padding: 0 12px;
  color: var(--text-primary);
  background: var(--surface-input);
  border: 1px solid #3A3F59;
  border-radius: 8px;
  font: inherit;
  font-size: 13px;
}

.ui-input:focus-visible {
  outline: none;
  border-color: var(--accent-purple);
  box-shadow: 0 0 0 3px rgba(168, 85, 247, 0.16);
}
```

### 4.7 Typography

Use Inter if already available as an appropriately licensed local asset. Otherwise use Segoe UI.

Do not fetch remote fonts during application startup.

```css
body {
  font-family: Inter, "Segoe UI", sans-serif;
  font-size: 14px;
  font-weight: 400;
  line-height: 1.45;
}
```

| Element | Desktop | Compact | Weight |
|---|---|---|---|
| Page title | 26px | 23px | 700 |
| Card title | 17px | 16px | 600 |
| Section heading | 15px | 14px | 600 |
| Standard text | 14px | 13px | 400 |
| Button text | 13px | 12px | 600 |
| Secondary description | 12px | 12px | 400 |
| Keyboard labels | 12px | 11px | 500 |
| Small metadata | 11px | 11px | 400 |
| Statistic values | 24px | 20px | 700 |

Do not reduce essential text below 12px merely to fit a layout. Small keyboard legends and secondary metadata may use 11px.

### 4.8 Icons

Use consistent outline icons from the application's existing icon library.

General interface icons:

- Navigation: 20px.
- Card headings: 22px.
- Buttons: 16px.
- Table rows: 16px.
- Status indicators: 14px.
- Tooltips: 14px.

Use original placeholder illustrations for consumables and skills.

Do not use game-owned images from the references as production assets without the required rights.

---

## 5. APPLICATION SHELL

### 5.1 Desktop sidebar

At 1440px width:

- Sidebar width: 204px.
- Logo area height: 64px.
- Horizontal padding: 12px.
- Navigation item height: 42px.
- Gap between items: 5px.
- Icon size: 20px.
- Icon-to-label gap: 12px.
- Active item radius: 8px.

The Keyboard Mapping navigation item is selected.

The active item uses the glossy purple treatment, but with a slightly weaker glow than a primary button.

The sidebar labels and routes must match the actual existing application. Do not create duplicate Dashboard, Accounts, Settings or profile pages simply because they appear in the reference.

If the application already has a shared sidebar, reuse it. The prototype may render a fixture shell for visual testing without altering production navigation.

### 5.2 Compact sidebar

At widths from 900px to 1099px:

- Sidebar width: 148px.
- Navigation item padding: 8px.
- Navigation label size: 12px.
- Long labels may wrap onto two lines.
- Header logo text must truncate safely.

Provide a user-controlled collapsed sidebar mode:

- Width: 56px.
- Icons centered.
- Text hidden.
- Tooltips on hover and focus.
- Active navigation item remains visible.

The collapsed state must be local UI state and must not modify production settings during this prototype.

### 5.3 Top application header

- Desktop height: 56px.
- Compact height: 50px.
- Background: "#0D0F1F".
- Bottom border: 1px solid "#30344E".
- Horizontal padding: 16px.
- Flex layout with left and right groups.

Left group:

- Product identity.
- Real engine status, or explicitly labelled demonstration status.
- Environment status, only if supplied by a verified state.

Right group:

- Current profile selector.
- Relevant save or duplicate controls.
- Existing native window controls, if applicable.

Never duplicate Windows title-bar buttons when the real application already provides them.

Never display "Engine Running" or "Lab Verified" merely because they appear in the reference.

Use actual state or clearly labelled demo data.

### 5.4 Page heading

The Keyboard Mapping page heading contains:

- 30×30px keyboard icon in cyan.
- Title: Keyboard Mapping.
- Subtitle: Configure and review your keyboard bindings.

Desktop heading bottom margin: 16px.

Compact heading bottom margin: 12px.

### 5.5 Internal tabs

The tab bar contains exactly four tabs:

- Keyboard
- Actions & Bindings
- Profiles
- Import / Scan

Desktop tab height: 42px.

Compact tab height: 36px.

Grid: four equal-width columns.

Gap: 8px desktop and 6px compact.

Active tab:

- Purple glossy gradient.
- Border: "#C084FC".
- Subtle outer glow.
- White text.
- Font weight: 600.

Inactive tabs:

- Dark secondary gradient.
- Border: "#30344E".
- Secondary text.

Switching tabs must preserve unsaved draft changes.

Use proper accessible tab semantics and keyboard navigation.

---

## 6. RESPONSIVE LAYOUT SYSTEM

The target is a resizable Windows desktop application.

Do not design exclusively for a maximized 1440px window.

Do not use browser zoom, CSS scale transforms or a screenshot of the interface to simulate responsiveness.

### 6.1 Breakpoints

| Window content width | Layout |
|---|---|
| 1440px and above | Full desktop layout |
| 1280–1439px | Standard desktop |
| 1100–1279px | Condensed desktop |
| 900–1099px | Compact stacked layout |
| Below 900px | Graceful narrow fallback |

```css
.module-page {
  min-width: 0;
  width: 100%;
  max-width: 1920px;
  margin-inline: auto;
  padding: 20px;
}

@media (min-width: 1100px) {
  .module-page {
    padding: 20px;
  }
}

@media (max-width: 1099px) {
  .module-page {
    padding: 14px;
  }

  .ui-card {
    padding: 12px;
  }
}

@media (max-width: 899px) {
  .module-page {
    padding: 10px;
  }
}
```

### 6.2 Full desktop at 1440×900

- Sidebar: 204px.
- Content padding: 20px on both sides.
- Available content width: approximately 1196px.
- Main content gap: 16px.
- Card spacing: 16px.

Right-hand contextual panels: 290–320px.

The primary content receives the remaining width.

### 6.3 Compact desktop at 1000×800

- Sidebar: 148px, optionally collapsed to 56px.
- Content padding: 14px.
- Main gap: 12px.
- Cards use smaller padding.
- Side panels move below the main content.
- Multi-column action categories become two or three columns.
- Long toolbars wrap.
- Page content scrolls vertically.

Do not squeeze every desktop card into a tiny two-column layout.

### 6.4 Narrow fallback below 900px

- Collapse the sidebar.
- Use single-column content.
- Allow keyboard navigation and numeric keypad sections to be opened separately.
- Keep all critical controls accessible.
- Allow local scrolling inside oversized components when necessary.
- Do not cause horizontal overflow across the entire application.

Do not impose a new native window minimum size without separate approval.

### 6.5 Vertical scrolling

The page heading and tabs remain visible when practical.

The main content has one primary vertical scrolling region.

Avoid multiple nested scrollbars, except for naturally bounded components such as a long profile list.

The save footer must remain reachable.

Scrollbar:

- Width: 8px.
- Track: transparent.
- Thumb: "#424861".
- Hover thumb: "#626987".
- Radius: 8px.

---

## 7. TAB 1 — KEYBOARD

References: 01 and 02.

This is the main visual keyboard configuration screen.

### 7.1 Desktop arrangement

Place the following in the left column:

1. Profile toolbar.
2. Full keyboard visualization.
3. Color legend.
4. Hotbar preview.
5. Screenshot import shortcut.

Place the Action Bindings panel in the right column, aligned with the top of the keyboard content.

```css
.keyboard-page-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 304px;
  align-items: start;
  gap: 16px;
}

@media (max-width: 1279px) {
  .keyboard-page-grid {
    grid-template-columns: minmax(0, 1fr) 268px;
    gap: 12px;
  }
}

@media (max-width: 1099px) {
  .keyboard-page-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
```

### 7.2 Profile toolbar

Height: approximately 56px desktop, with natural wrapping in compact mode.

Contents:

- Label: Profile.
- Profile dropdown.
- Save Changes.
- Reset to Default.
- Import Screenshot.

Desktop dropdown width: 220–260px.

The remaining buttons align to the right.

At compact widths, wrap buttons onto a second row if necessary.

Save Changes is disabled when:

- There are no changes.
- A binding conflict prevents saving.
- A required field is invalid.
- The selected profile is read-only.
- Existing application state does not permit configuration changes.

In the prototype, saving commits draft values to isolated mock state only.

### 7.3 Full keyboard visualization

Build an accurate standard ANSI 104-key keyboard.

Do not use a static bitmap.

Include:

- Escape.
- F1–F12.
- Print Screen.
- Scroll Lock.
- Pause.
- Number row.
- QWERTY letter rows.
- Tab, Caps Lock, Shift, Ctrl and Alt.
- Windows and Menu keys.
- Enter, Backspace and Space.
- Insert, Home, Page Up, Delete, End and Page Down.
- All four arrow keys.
- Complete numeric keypad.

Use three proportional sections:

```css
.keyboard-board {
  display: grid;
  grid-template-columns:
    minmax(0, 15fr)
    minmax(0, 3fr)
    minmax(0, 4fr);

  gap: 12px;
  container-type: inline-size;
}

.keyboard-row {
  display: flex;
  gap: 0;
  min-width: 0;
}

.key-wrapper {
  flex: var(--key-units, 1) 1 0;
  min-width: 0;
  padding: 2px;
}
```

The main alphanumeric block has a width of 15 keyboard units.

Use proportional widths:

| Key | Width units |
|---|---|
| Standard key | 1 |
| Tab | 1.5 |
| Backslash | 1.5 |
| Caps Lock | 1.75 |
| Backspace | 2 |
| Enter | 2.25 |
| Left Shift | 2.25 |
| Right Shift | 2.75 |
| Ctrl / Alt / Win / Menu | 1.25 |
| Space | 6.25 |
| Numpad 0 | 2 |

Numpad Enter and Plus span two rows.

Maintain physical separation between the alphanumeric section, navigation cluster and numeric keypad.

Every key must have a unique internal identifier.

Distinguish:

- Left and right Shift.
- Left and right Ctrl.
- Left and right Alt.
- Standard Enter and Numpad Enter.
- Standard digits and numeric keypad digits.

The internal identifier must not depend only on the displayed character.

Do not incorrectly treat a ten-slot hotbar as the complete keyboard.

### 7.4 Key appearance

Desktop key height: 36–40px.

Compact key height: 30–34px.

Minimum practical width for a standard key: 28px.

If available space cannot maintain that width, move the secondary keyboard sections below or into a clearly labelled expandable section.

```css
.keyboard-key {
  position: relative;
  width: 100%;
  min-width: 0;
  height: 38px;

  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;

  border: 1px solid #484D69;
  border-radius: 6px;

  background: linear-gradient(
    180deg,
    #2A2E48 0%,
    #1B1E34 54%,
    #111426 100%
  );

  color: #F4F5FC;

  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.14),
    0 2px 3px rgba(0, 0, 0, 0.45);

  font-size: 12px;
  cursor: pointer;
}
```

Assigned key category colors:

- Movement: cyan.
- Combat: red.
- Consumables: gold.
- Skills: purple.
- Application controls: blue.
- Unassigned: neutral gray.
- Conflict: red warning treatment.
- Reserved: muted gray with lock icon.

Use colored borders and lightly tinted backgrounds, not solid bright backgrounds.

```css
.keyboard-key[data-category="movement"] {
  border-color: #22D3EE;
  background: linear-gradient(
    180deg,
    #123345,
    #0C192C
  );

  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.12),
    0 0 8px rgba(34, 211, 238, 0.20);
}

.keyboard-key[data-selected="true"] {
  outline: 2px solid #C084FC;
  outline-offset: 2px;
}

.keyboard-key[data-conflict="true"] {
  border-color: #FB526C;
  box-shadow: 0 0 8px rgba(251, 82, 108, 0.25);
}
```

Assigned keys contain:

- Physical key label near the top.
- Small action icon centered below it.
- Tooltip containing the assigned action's full name.

Icons: 16–19px desktop, 14–16px compact.

Do not overlap icon and label.

### 7.5 Keyboard interactions

Clicking a key:

- Selects the key.
- Highlights it visually.
- Displays its assigned action.
- Opens or updates the Action Bindings inspector.

Clicking an unassigned key:

- Shows an empty state.
- Offers assignment to an available, supported action.

Right-clicking a key:

- Opens a local context menu with Inspect, Edit and Clear options when applicable.

Reserved keys:

- Cannot be reassigned.
- Show a lock and an explanatory tooltip.

F12 must remain reserved for emergency stop. Never use it for Open Settings or another conflicting action.

All interactions modify prototype data only.

No keyboard button may trigger actual game input.

### 7.6 Keyboard color legend

Place the legend below the keyboard.

Each item includes:

- 14×14px colored square.
- 1px colored border.
- Radius: 4px.
- Label in 12px text.

Use flex-wrap and 12px gaps.

On compact screens, allow the legend to occupy two lines.

### 7.7 Action Bindings inspector

Desktop: right-hand vertical card.

Compact: below the keyboard, displayed as responsive category cards.

Categories:

- Movement.
- Combat.
- Potions.
- Skills.
- App Controls.

Each category has:

- Category icon.
- Category title.
- Count derived from actual draft data.
- Expand/collapse chevron.
- List of available actions.

Each action row:

- Minimum height: 30px.
- Icon: 16px.
- Action name.
- Assigned key in a pill-shaped key label.
- Edit control when editing is available.

Key label:

- Minimum width: 42px.
- Height: 23px.
- Border radius: 5px.
- Font: 11px.
- Background: "#20243A".
- Border: "#626887".

Display unsupported future actions as disabled examples or omit them from the editable catalog. Never present them as operational.

The edit switch controls local editing state only. It must not enable engine capabilities.

### 7.8 Hotbar Preview

The hotbar card appears below the keyboard and inspector in the layout defined by the references.

Desktop:

- Ten square slots in one row.
- Slot size: approximately 52×52px.
- Gap: 8px.
- Key label below each slot.
- Optional contextual help on the right.

Compact:

- Slot size: 42–48px.
- Hide the dedicated side help panel and show its information below or in a tooltip.
- Wrap slots only when necessary.

Each occupied slot displays a clearly identifiable placeholder icon.

Empty slots display a muted plus sign.

The hotbar is a visual preview of draft assignments.

Never assume the hotbar position proves which physical key is assigned.

### 7.9 Import shortcut

At the bottom, display a screenshot import card with:

- Purple image icon.
- Title: Import Keyboard Screenshot.
- Description: Review bindings from a locally selected image.
- Import Screenshot button.

Clicking it navigates to the Import / Scan tab and opens the manual file selection flow.

---

## 8. TAB 2 — ACTIONS & BINDINGS

References: 03 and 04.

This page provides a detailed list-based alternative to the visual keyboard.

All values must remain synchronized with the Keyboard tab.

### 8.1 Desktop layout

Left column:

- Search and filters.
- Conflict warning.
- Action categories.
- Save and reset controls.

Right column, approximately 300px wide:

- Binding Summary.
- Compact keyboard preview.
- Hotbar preview.
- Configuration notes.

### 8.2 Search and filters

Search field placeholder:

"Search action or key..."

The search must filter by:

- Action name.
- Assigned key display label.
- Category.
- Supported action identifier where helpful.

Search updates the visible list locally.

Category filter options:

- All.
- Movement.
- Combat.
- Potions.
- Skills.
- App Controls.

Status filters:

- All.
- Assigned.
- Unassigned.
- Conflicts.

Selected filters use a purple border and background tint.

The search field and filters must wrap cleanly on compact screens.

### 8.3 Action category cards

Each category card contains:

- Category icon.
- Title.
- Short description.
- Action count.
- Expand/collapse control.
- List of action rows.

Use category-specific tinted header backgrounds.

Movement:

```css
background: linear-gradient(
  90deg,
  rgba(34, 211, 238, 0.12),
  rgba(34, 211, 238, 0.015)
);
```

Use equivalent low-opacity treatments for red, gold, purple and blue categories.

Desktop row height: 36px.

Compact row height: minimum 34px.

A row includes:

- Icon.
- Action name.
- Optional short description.
- Current assignment.
- Rebind.
- Clear.

Where space is limited, hide the secondary description or place edit controls in a contextual menu.

Do not hide the current key assignment.

### 8.4 Rebind dialog

When the user selects Rebind, open a modal.

Desktop width: 460px.

Compact width: "min(460px, calc(100% - 32px))".

Contents:

- Title: Change key binding.
- Name of the selected action.
- Current assignment.
- Large focused key-capture area.
- Helper text: Press a key while this dialog is focused.
- Selected new key.
- Conflict or reserved-key warning.
- Cancel and Confirm buttons.

Only capture ordinary key events inside the focused dialog.

Do not install global hooks.

Ignore repeated keydown events while the user holds a key.

Do not capture input from unrelated applications.

A reserved application shortcut must not be intercepted or reassigned.

The user can cancel using the dialog button or Escape where consistent with existing application behavior.

Confirm remains disabled until a valid selection exists.

### 8.5 Conflict handling

A conflict is derived from the configuration data and applicable binding rules.

Never display fake conflict counts.

When two incompatible actions share a key:

- Highlight the affected rows.
- Highlight the corresponding keyboard key.
- Display the action names causing the conflict.
- Prevent committing an invalid configuration.
- Allow the user to edit or clear the conflicting draft assignments.

Conflict banner:

- Background: "rgba(251, 82, 108, 0.09)".
- Border: "rgba(251, 82, 108, 0.50)".
- Border radius: 8px.
- Padding: 10px 12px.
- Warning icon: 18px.

When no conflicts exist, remove the banner instead of leaving an empty red box.

### 8.6 Binding Summary

Display three summary values:

- Assigned.
- Conflicts.
- Unassigned.

Each statistic tile:

- Minimum height: 68px.
- Icon: 18px.
- Value: 24px desktop, 20px compact.
- Label: 12px.

Counts are derived from the current draft.

The compact keyboard preview and hotbar preview must update immediately when draft data changes.

Do not add actual gameplay preset behavior because of sample Melee, Ranged or Potion Heavy buttons in the references.

If templates are included in the prototype, they must be explicitly labelled demonstration templates and operate only on mock data.

Any Test button in this screen must validate the draft locally. Rename it "Validate Bindings" to avoid implying a live game test.

---

## 9. TAB 3 — PROFILES

References: 05 and 06.

This page allows the user to manage different keyboard configuration drafts.

Do not implement a second production profile system.

The prototype should use an isolated profile adapter and mock data.

### 9.1 Desktop layout

Use three columns:

- Profile library: 250px.
- Selected profile details: flexible.
- Profile actions and validation: 248px.

```css
.profiles-grid {
  display: grid;
  grid-template-columns:
    250px
    minmax(0, 1fr)
    248px;
  gap: 16px;
  align-items: start;
}

@media (max-width: 1279px) {
  .profiles-grid {
    grid-template-columns:
      220px
      minmax(0, 1fr);
  }

  .profiles-sidebar-actions {
    grid-column: 1 / -1;
  }
}

@media (max-width: 1099px) {
  .profiles-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
```

At compact widths, the profile library becomes a responsive grid above the details form.

Use two profile cards per row when space permits.

Do not force four cards into one row if their labels become unreadable.

### 9.2 Profile library

Header:

- Stack icon.
- Title: Profiles Library.
- Search input.
- Optional filter control.

Each profile card contains:

- Profile icon.
- Profile name.
- Short description.
- Assigned-key count.
- Active or Default state, if applicable.
- Overflow menu.
- Unsaved changes marker, if applicable.

Profile card height: minimum 92px.

Selected card:

- Purple border.
- Purple-tinted gradient.
- Soft glow.
- Visually distinct from the active profile state.

Selecting a card changes the profile being edited. It must not automatically change the profile currently applied elsewhere.

Use separate state for selected and active profile IDs.

### 9.3 Profile Details

Form fields:

- Profile name.
- Description.
- Optional tags if supported by the isolated mock schema.
- Read-only state when applicable.

Profile name:

- Required.
- Maximum 60 characters.
- Trim surrounding whitespace.
- Reject duplicate names according to the agreed prototype rules.

Description:

- Optional.
- Maximum 200 characters.
- Display character counter.

Do not introduce map categories, automatic switching, backup options, linked routes or safety toggles as working production features unless separately approved.

The generated reference contains examples of such controls. They must not be mistaken for requirements to develop additional engine behavior.

### 9.4 Assigned Keys Preview

Display a smaller, non-editing keyboard visualization based on the selected profile's assignments.

Clicking View All navigates to the Keyboard tab with the selected profile still in context.

Below the preview, display compact summary cards:

- Movement assignments.
- Combat assignments.
- Consumable assignments.
- Skill assignments.

Only display counts derived from the selected profile.

### 9.5 Profile Actions

Available operations:

- Create New.
- Duplicate.
- Rename.
- Set as Default.
- Export JSON.
- Import JSON.
- Delete.

These operations affect isolated prototype state only.

**Create New**

Open a modal with:

- Profile name.
- Optional description.
- Starting point: blank or copy of an existing demonstration profile.

**Duplicate**

Generate a draft copy.

Suggested name:

"Original Profile — Copy"

Allow the user to change it.

**Delete**

Open a confirmation dialog.

Show the exact profile name.

Use a red Delete button.

Do not delete a system/read-only profile.

Do not automatically delete or alter production files.

**Export JSON**

Export only the isolated configuration draft.

Never include:

- Firebase tokens.
- Passwords.
- Account identifiers.
- Authentication data.
- Developer paths.
- Logs.
- Screenshots.

**Import JSON**

Validate:

- Schema version.
- Expected object structure.
- Supported action identifiers.
- Duplicate entries.
- Field types.
- File size.

Reject malformed files with a useful error message.

Treat imported strings as data, never executable content.

Do not apply an imported profile without explicit review.

### 9.6 Validation panel

Show:

- Configuration valid or invalid.
- Number of conflicts.
- Missing required assignments.
- Unsupported draft entries, if present.

Validation status must be calculated, not hardcoded.

The Version History shown in the references must not become a new production history system.

If needed for visual fidelity, demonstrate it with clearly labelled fixture history inside the prototype.

Do not fabricate real revision numbers or timestamps.

### 9.7 Unsaved changes

Show an Unsaved Changes indicator when the draft differs from the saved prototype profile.

When changing profiles with unsaved changes, open a dialog with:

- Save Draft.
- Discard.
- Cancel.

Switching among the four internal tabs must preserve the draft without prompting.

---

## 10. TAB 4 — IMPORT / SCAN

References: 07 and 08.

This page demonstrates the complete local image-import and review workflow.

The source image may be a user-provided screenshot of keyboard settings or a hotbar.

The current milestone implements image selection, preview, review UI and manually editable demonstration results.

It does not implement a real game recognition engine.

### 10.1 Desktop layout

Left column:

1. Add Screenshot.
2. Detected Items preview.
3. Suggested Bindings review.

Right column:

1. Import settings.
2. Results summary.
3. Before / After comparison.
4. Help and troubleshooting.

Approximate split: 56% left and 44% right.

```css
.import-grid {
  display: grid;
  grid-template-columns:
    minmax(0, 1.15fr)
    minmax(0, 0.85fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1099px) {
  .import-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }
}
```

### 10.2 Step 1 — Add Screenshot

Upload area:

- Desktop minimum height: 180px.
- Compact minimum height: 140px.
- Border: 2px dashed "#A855F7".
- Radius: 12px.
- Background: subtle purple gradient.
- Centered upload icon: 36px.
- Main label: 15px, weight 600.
- Secondary description: 12px.

```css
.screenshot-dropzone {
  display: grid;
  place-items: center;
  min-height: 180px;
  padding: 20px;

  border: 2px dashed #A855F7;
  border-radius: 12px;

  background: linear-gradient(
    145deg,
    rgba(109, 40, 217, 0.13),
    rgba(168, 85, 247, 0.035)
  );
}

.screenshot-dropzone[data-dragging="true"] {
  border-color: #D8B4FE;
  background: rgba(168, 85, 247, 0.16);
}
```

Supported image types:

- PNG.
- JPEG / JPG.
- WebP.

Maximum file size: 10 MiB.

Maximum decoded image dimensions: 4096×4096.

Validate the actual image content, not only the filename extension.

Provide:

- Import Screenshot.
- Drag and drop.
- Paste Image, when explicitly initiated and supported by the host.
- Remove image.
- Replace image.

Images remain local and in memory for preview.

Do not upload them to Firebase or another service.

Do not automatically save them to disk.

Release object URLs and image resources when the file is replaced, removed or the screen is unmounted.

### 10.3 Screenshot preview

Display the original image with:

- "object-fit: contain".
- Original aspect ratio.
- Dark surrounding background.
- Optional manually controlled crop or zoom.
- Remove and Replace controls.

Do not stretch the image.

Do not hide missing sections of the source image.

The image preview must clearly distinguish the original screenshot from generated or demonstration results.

### 10.4 Step 2 — Detected Items

Each item card contains:

- Placeholder icon or locally selected image fragment.
- Proposed label.
- Proposed key, if available.
- Classification state.
- Edit button.
- Review status.

Supported visual states:

- Unreviewed.
- Manually confirmed.
- Unknown.
- Empty.
- Conflict.
- Demonstration result.

The prototype must not display fabricated confidence percentages such as 96% or 99%.

If no actual recognition provider exists, display:

"Demo result — manual review required."

Unknown items must remain Unknown until the user supplies a classification.

Never convert an uncertain suggestion into a confirmed result automatically.

### 10.5 Edit Item dialog

Contains:

- Item preview.
- Item label field.
- Category selector.
- Proposed key.
- Review status.
- Save and Cancel.

Use an existing supported action catalog or explicitly labelled demonstration entries.

Do not implement recognition-to-executor wiring.

### 10.6 Step 3 — Suggested Bindings

Display a review table with:

- Item or action.
- Current assignment.
- Suggested assignment.
- Validation status.
- Edit action.
- Include/exclude checkbox.

Desktop: table layout.

Compact: stacked rows or cards with visible labels.

Rules:

- Never infer a physical key solely from its visual slot position.
- Never silently overwrite an existing assignment.
- Never apply reserved-key assignments.
- Conflicting suggestions require correction before committing.
- Unsupported entries cannot become active capabilities.

### 10.7 Import settings

Show only settings that have an actual effect in the prototype.

Allowed controls:

- Preview image.
- Show reviewed items only.
- Show unknown items.
- Clear demonstration results.
- Reset manual corrections.

The references show OCR, automatic skill detection, sensitivity and confidence controls.

Do not implement nonfunctional production switches for these features.

If included as future UI placeholders, they must be disabled with an explicit explanation.

### 10.8 Results Summary

Display actual local counts:

- Items reviewed.
- Unknown items.
- Selected suggestions.
- Conflicts.

Do not display made-up detection accuracy.

Use green only for confirmed valid states.

Unknown entries should use amber or neutral gray, depending on severity.

### 10.9 Before / After comparison

Desktop:

- Two clearly labelled preview rows.
- Current draft.
- Proposed draft.

Compact:

- Stack Current above Proposed.
- Keep both previews readable.
- Highlight changed entries.

Use subtle purple outlines around changed assignments.

No change is applied until the user explicitly confirms.

### 10.10 Apply footer

Buttons:

- Apply to Draft.
- Save as New Draft.
- Cancel.

Apply to Draft:

- Updates only selected, valid prototype entries.
- Preserves unrelated assignments.
- Does not send input.
- Does not change production configuration.
- Displays a summary of changes.

Save as New Draft:

- Creates a separate isolated mock profile.
- Requires a valid profile name.

Cancel:

- Discards the import operation.
- Preserves the previously saved draft.

---

## 11. SHARED MODALS, TOOLTIPS AND NOTIFICATIONS

### 11.1 Modal styling

```css
.modal-backdrop {
  background: rgba(3, 5, 14, 0.76);
}

.ui-modal {
  width: min(480px, calc(100% - 32px));
  max-height: calc(100dvh - 32px);
  overflow-y: auto;

  padding: 24px;
  border: 1px solid #515675;
  border-radius: 16px;

  background: linear-gradient(
    155deg,
    #20243E,
    #101326
  );

  box-shadow:
    0 18px 60px rgba(0, 0, 0, 0.55),
    0 0 18px rgba(168, 85, 247, 0.12);
}
```

Every modal must include:

- Clear heading.
- Close control where appropriate.
- Explicit primary action.
- Cancel action.
- Focus management.
- Keyboard accessibility.
- Focus restoration to the originating control.

Do not use heavy backdrop blur that adds unnecessary GPU or CPU usage.

### 11.2 Tooltips

- Background: "#252940".
- Text: "#F4F5FC".
- Border: "#4B506B".
- Font: 12px.
- Padding: 8px 10px.
- Radius: 6px.
- Maximum width: 260px.

Show tooltips on hover and keyboard focus.

Useful tooltip targets:

- Reserved keys.
- Disabled controls.
- Unrecognized items.
- Truncated labels.
- Icon-only buttons.
- Conflicting assignments.

### 11.3 Notifications

Use the existing application notification system where available.

For the prototype, use local notifications:

- Success: green icon.
- Warning: amber icon.
- Error: red icon.
- Information: cyan icon.

Examples:

- Draft saved.
- Binding conflict detected.
- Profile duplicated.
- Unsupported file format.
- Image removed.
- Changes discarded.

Do not display success before an operation actually succeeds.

Do not show a notification for every minor hover or selection event.

---

## 12. STATE MANAGEMENT

Keep a single source of truth for the module.

Do not maintain independent binding arrays in each tab.

Suggested isolated TypeScript model:

```ts
type KeyboardCategory =
  | "movement"
  | "combat"
  | "potions"
  | "skills"
  | "app-control";

type BindingStatus =
  | "assigned"
  | "unassigned"
  | "conflict"
  | "reserved"
  | "unsupported";

interface KeyboardBindingDraft {
  actionId: string;
  label: string;
  category: KeyboardCategory;
  keyCode: string | null;
  displayKey: string | null;
  iconId: string | null;
  supported: boolean;
  editable: boolean;
}

interface KeyboardProfileDraft {
  id: string;
  name: string;
  description: string;
  bindings: KeyboardBindingDraft[];
  readOnly: boolean;
}

interface KeyboardModuleState {
  activeTab:
    | "keyboard"
    | "bindings"
    | "profiles"
    | "import";

  selectedProfileId: string | null;
  activeProfileId: string | null;
  selectedKeyCode: string | null;
  selectedActionId: string | null;

  isEditMode: boolean;
  isSidebarCollapsed: boolean;

  savedProfiles: KeyboardProfileDraft[];
  draftProfile: KeyboardProfileDraft | null;
}
```

Derive the following from state:

- Assignment counts.
- Conflict counts.
- Unassigned counts.
- Keyboard key category.
- Hotbar contents.
- Unsaved changes.
- Validation messages.
- Save button availability.

Do not store derived values independently when doing so risks inconsistencies.

Use the existing application state-management approach if suitable.

Do not introduce a second global state library just for this module.

During this prototype, the state must remain isolated from engine configuration and production persistence.

---

## 13. COMPONENT ARCHITECTURE

Suggested folder structure:

```
features/
  keyboard-mapping/
    KeyboardMappingPage.tsx
    KeyboardMappingTabs.tsx
    keyboardMapping.types.ts
    keyboardMapping.tokens.css

    state/
      keyboardMappingStore.ts
      keyboardMappingSelectors.ts
      keyboardMappingValidation.ts
      keyboardMappingFixtures.ts

    components/
      KeyboardBoard.tsx
      KeyboardSection.tsx
      KeyboardRow.tsx
      KeyboardKey.tsx
      KeyboardLegend.tsx
      BindingRow.tsx
      ActionCategoryCard.tsx
      BindingSummary.tsx
      HotbarPreview.tsx
      ProfileToolbar.tsx
      ProfileCard.tsx
      ProfileLibrary.tsx
      ProfileDetails.tsx
      ScreenshotDropzone.tsx
      ScreenshotPreview.tsx
      ImportReviewTable.tsx
      BeforeAfterPreview.tsx

    dialogs/
      RebindDialog.tsx
      EditItemDialog.tsx
      CreateProfileDialog.tsx
      DeleteProfileDialog.tsx
      UnsavedChangesDialog.tsx

    tabs/
      KeyboardTab.tsx
      ActionsBindingsTab.tsx
      ProfilesTab.tsx
      ImportScanTab.tsx

    styles/
      keyboardMapping.layout.css
      keyboardMapping.components.css
      keyboardMapping.responsive.css

    tests/
```

Adapt the structure to the existing repository conventions rather than introducing an unnecessary new architecture.

Shared UI primitives must be reused.

Do not duplicate the keyboard component for each tab or breakpoint.

Do not duplicate CSS definitions between desktop and compact layouts.

Keep the prototype in a separate branch or worktree and do not merge it into active V1 development.

---

## 14. PERFORMANCE REQUIREMENTS

The application should remain lightweight.

The decorative effects must not introduce significant ongoing rendering cost.

Requirements:

- No continuously animated neon glow.
- No animated background particles.
- No unnecessary polling.
- No large blurred layers across the entire screen.
- No remote font downloads during startup.
- No repeated decoding of unchanged images.
- No unnecessary rerender of every key when unrelated state changes.
- Release image resources when no longer needed.

Use CSS gradients, borders and static shadows for the premium appearance.

Animation duration:

- Hover: 120–150ms.
- Press: 80–100ms.
- Dialog transition: maximum 180ms.
- Expand/collapse: maximum 180ms.

Honor reduced-motion preferences.

```css
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.01ms !important;
    transition-duration: 0.01ms !important;
  }
}
```

Do not spend time on speculative optimization. Address measurable UI performance issues only.

---

## 15. RESPONSIVE ACCEPTANCE MATRIX

Test every internal tab at the following CSS viewport sizes:

| Width × Height | Expected behavior |
|---|---|
| 1920×1080 | Full desktop, controlled maximum content width |
| 1440×900 | Match desktop references |
| 1280×800 | Condensed desktop |
| 1200×800 | Side panels narrowed where appropriate |
| 1100×800 | Transition layout |
| 1000×800 | Match compact layout principles |
| 900×700 | Compact layout without clipping |
| 900×600 | Vertical scrolling, all controls accessible |
| 760×600 | Graceful narrow fallback |

Also verify Windows display scaling where practical:

- 100%.
- 125%.
- 150%.

Do not assume monitor resolution equals CSS viewport width.

Verify:

- No overlapping cards.
- No clipped text.
- No overlapping keyboard labels.
- No horizontal overflow of the complete application.
- No inaccessible save or cancel buttons.
- No unusably small interactive controls.
- No unexpected layout jumps when tabs change.
- Draft state preserved during resizing.
- Expanded and collapsed sidebar layouts.
- Dialog accessibility on compact windows.

Do not compromise the emergency-stop shortcut during keyboard editing.

---

## 16. FUNCTIONAL UI ACCEPTANCE

The prototype passes when:

1. All four internal tabs are complete.
2. All eight supplied references have a corresponding rendered view.
3. The keyboard includes all 104 standard ANSI keys.
4. Every available key has a unique identity.
5. Selecting a key updates the inspector.
6. Binding changes remain synchronized across all tabs.
7. Conflicts are calculated correctly.
8. Reserved keys cannot be reassigned.
9. Profile creation, duplication and editing work with isolated mock state.
10. Unsaved changes are preserved or explicitly discarded.
11. Local screenshot import and preview work.
12. Unknown items remain unconfirmed.
13. Demonstration recognition results are clearly labelled.
14. Applying suggestions requires explicit confirmation.
15. Invalid imported JSON is rejected.
16. The responsive layouts work without clipping.
17. No synthetic input is generated.
18. Existing safety and authorization mechanisms remain unchanged.
19. No production data is modified.
20. No unsupported functionality is represented as operational.

---

## 17. REQUIRED VISUAL VERIFICATION

This step is mandatory.

Do not report the implementation as visually complete merely because the React build succeeds.

Render and capture the actual implemented application at:

- 1440×900.
- 1000×800.

Produce eight actual implementation screenshots (in `docs/keyboard-mapping/implementation/`):

```
implementation/
  01-keyboard-desktop-actual.png
  02-keyboard-compact-actual.png
  03-bindings-desktop-actual.png
  04-bindings-compact-actual.png
  05-profiles-desktop-actual.png
  06-profiles-compact-actual.png
  07-import-desktop-actual.png
  08-import-compact-actual.png
```

Compare each rendered screenshot to its supplied reference.

Check:

- Overall page composition.
- Sidebar proportions.
- Header alignment.
- Typography hierarchy.
- Card placement.
- Card background gradients.
- Border colors.
- Button gradients.
- White translucent glossy highlights.
- Selected tab glow.
- Icon placement.
- Keyboard geometry.
- Padding and gaps.
- Compact layout reflow.
- Visual consistency across all four tabs.

Correct material visual differences before reporting completion.

Use approved browser or screenshot tools only.

If visual capture is unavailable, explicitly report that visual acceptance is pending. Do not claim it was performed.

Do not bypass any desktop-control restriction.

---

## 18. FINAL DELIVERY REPORT

At completion provide:

- Files created or changed.
- Component architecture.
- Design tokens implemented.
- Implemented interactions.
- Responsive layout results.
- Unit test results.
- React build result.
- Eight rendered implementation screenshots.
- Known visual deviations from the references.
- Unsupported or deferred behavior.
- Confirmation that the work remains isolated.
- Confirmation that production configuration and authorization were not changed.

Do not merge into the active V1 branch without explicit approval.

Do not implement additional engine features while completing this UI module.

The goal is a polished, accurate, reusable Keyboard Mapping interface with a coherent visual language, responsive desktop layouts, accessible interactions and no dependency on unfinished production integrations.

The visual result should be recognizably faithful to the supplied references while following the exact functional and safety boundaries in this specification.
