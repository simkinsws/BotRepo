/* The Keyboard Mapping page (spec revision 3): ONE page, no tabs. The heading with "Import from game...", the page-
   state messages, the virtual keyboard, ONE inspector of two cards ("Selected key" under the keyboard, "The bot
   presses" beside it) and ONE action bar (Discard / Reset to defaults / Save). The editor (KeyboardMappingEditor) is
   the same component in the page and in the wizard's Keys step; below an editor width of 1000 px it uses the compact
   layout (7.2), below 640 px its two cards stack. It renders inside a design-system DsScope. Wrap it in <KeysPageProvider>.
   PREVIEW: mock data through an injected backend; nothing here calls the bridge, sends input or touches the game. */
// the design-system scope first, so the design-system stylesheets precede the module's own
import { DsScope } from "@/components/ui/ds-scope";
import { useCallback } from "react";
import { ToastStack } from "@/components/ui/feedback";
import { cx } from "@/components/ui/ds-context";
import "./styles/keyboardMapping.components.css";
import "./styles/keyboardMapping.layout.css";
import "./styles/keyboardMapping.responsive.css";
import "./styles/keyboardMapping.page.css";
import { IconDefs } from "./components/icons";
import { BotPressesCard } from "./components/BotPressesCard";
import { EditorHeader } from "./components/EditorHeader";
import { ItemPicker } from "./components/ItemPicker";
import { KeysActionBar } from "./components/KeysActionBar";
import { KeysBoardCard } from "./components/KeysBoardCard";
import { PageBanners } from "./components/PageBanners";
import { SelectedKeyCard } from "./components/SelectedKeyCard";
import { ImportDialog } from "./dialogs/ImportDialog";
import { RoleKeyDialog } from "./dialogs/RoleKeyDialog";
import { useKeys } from "./state/keysPageStore";

/** The editor: the same component for the page and the wizard's Keys step (its own action bar in both). `fill`: the
    host gives the editor a bounded height; the content then scrolls in its own region above the action bar, so the bar
    never covers content (owner rule, page stylesheet). */
export function KeyboardMappingEditor({ variant = "page", className, tooltips = true, fill = false }: {
  variant?: "page" | "wizard"; className?: string; tooltips?: boolean; fill?: boolean;
}) {
  const { state, dispatch } = useKeys();
  const dismiss = useCallback((id: number) => dispatch({ type: "toast/dismiss", id }), [dispatch]);
  return (
    <DsScope className={cx("km-editor", fill && "km-editor--fill", className)} data-variant={variant} tooltips={tooltips}>
      <IconDefs />
      {/* the measured box of the compact layout (a CSS size query); the popover, the dialogs and the toasts stay outside it, so their
          fixed position keeps the window as its reference */}
      <div className="km-editor__main">
        {/* the content: with `fill` its own scrolling region, the action bar under it */}
        <div className="km-editor__body">
          <EditorHeader variant={variant} />
          <PageBanners />
          {/* desktop: the keyboard with "Selected key" under it, "The bot presses" on the right; compact: the keyboard
              full width, the two cards side by side under it (page stylesheet, grid areas) */}
          <div className="km-editor__grid">
            <KeysBoardCard />
            <SelectedKeyCard />
            <BotPressesCard />
          </div>
        </div>
        <KeysActionBar />
      </div>
      {state.picker?.target === "draft" && <ItemPicker />}
      {state.dialog?.kind === "roleKey" && <RoleKeyDialog role={state.dialog.role} />}
      {state.importing && <ImportDialog />}
      <ToastStack items={state.toasts} onDismiss={dismiss} />
    </DsScope>
  );
}

/** The page: the editor fills the app's content region; its content scrolls above the action bar. `tooltips={false}` when the host already runs a
    tooltip layer over an element that contains this page. */
export function KeyboardMappingPage({ className, tooltips = true }: { className?: string; tooltips?: boolean }) {
  return (
    <div className={cx("km-page", className)}>
      <div className="km-page__scroll km-page__scroll--editor">
        <div className="km-page__panel km-page__panel--editor">
          <KeyboardMappingEditor tooltips={tooltips} fill />
        </div>
      </div>
    </div>
  );
}
