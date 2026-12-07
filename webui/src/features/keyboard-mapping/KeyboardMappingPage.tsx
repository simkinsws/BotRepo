/* The Keyboard Mapping module page (an isolated UI prototype, spec 3): heading, four tabs, one scrolling panel, the
   page-level dialogs, context menu and toasts. It renders inside a design-system DsScope (shared components, the one
   token source and the one tooltip layer). Mock state only; nothing here sends input, installs a hook, touches the
   network or writes to disk. Wrap it in <KeyboardMappingProvider>. */
// the design-system scope first, so the design-system stylesheets precede the module's own
import { DsScope } from "@/components/ui/ds-scope";
import { useCallback, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Keyboard } from "lucide-react";
import { ToastStack } from "@/components/ui/feedback";
import { cx } from "@/components/ui/ds-context";
import { HeaderControls } from "./components/HeaderControls";
import "./styles/keyboardMapping.components.css";
import "./styles/keyboardMapping.layout.css";
import "./styles/keyboardMapping.responsive.css";
import { IconDefs } from "./components/icons";
import { KeyMenu, type MenuState } from "./components/overlays";
import { KeyboardMappingTabs, panelId, tabId } from "./KeyboardMappingTabs";
import type { TabId } from "./keyboardMapping.types";
import { KEY_BY_ID, RESERVED_KEYS } from "./state/keyboardLayout";
import { useKM } from "./state/keyboardMappingStore";
import { UiCtx, type DialogSpec, type Ui } from "./ui";
import { AssignKeyDialog } from "./dialogs/AssignKeyDialog";
import { RebindDialog } from "./dialogs/RebindDialog";
import { UnsavedChangesDialog } from "./dialogs/UnsavedChangesDialog";
import { ProfileDialogs } from "./dialogs/ProfileDialogs";
import { EditItemDialog } from "./dialogs/EditItemDialog";
import { KeyboardTab } from "./tabs/KeyboardTab";
import { ActionsBindingsTab } from "./tabs/ActionsBindingsTab";
import { ProfilesTab } from "./tabs/ProfilesTab";
import { ImportScanTab } from "./tabs/ImportScanTab";

/** `tooltips={false}` when the host already runs a tooltip layer over an element that contains this page;
    `headerSlot`: an element in the host header where the profile controls are portalled. */
export function KeyboardMappingPage({ className, tooltips = true, headerSlot }: {
  className?: string; tooltips?: boolean; headerSlot?: HTMLElement | null;
}) {
  const { state, dispatch, d } = useKM();
  const [dialog, setDialog] = useState<DialogSpec | null>(null);
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [pickFile, setPickFile] = useState(false);

  const goTab = useCallback((tab: TabId, opts?: { pickFile?: boolean }) => {
    if (opts?.pickFile) setPickFile(true);
    dispatch({ type: "tab", tab });
  }, [dispatch]);
  const keysRef = useRef(d.keys);
  keysRef.current = d.keys;
  const openKeyMenu = useCallback((keyId: string, x: number, y: number) => {
    const k = KEY_BY_ID.get(keyId);
    const s = keysRef.current.get(keyId);
    if (!k || !s) return;
    dispatch({ type: "selectKey", keyCode: keyId });
    setMenu({ keyId, x, y, title: s.bindings.length ? `${k.name}: ${s.bindings.map((b) => b.label).join(", ")}` : k.name,
      assigned: s.bindings.length > 0, reserved: keyId in RESERVED_KEYS });
  }, [dispatch]);
  const ui = useMemo<Ui>(() => ({ open: setDialog, openKeyMenu, goTab, pickFile, clearPickFile: () => setPickFile(false) }),
    [openKeyMenu, goTab, pickFile]);
  const closeDialog = useCallback(() => setDialog(null), []);
  const closeMenu = useCallback(() => setMenu(null), []);
  const dismiss = useCallback((id: number) => dispatch({ type: "toast/dismiss", id }), [dispatch]);

  const tab = state.activeTab;
  const menuKey = menu ? d.keys.get(menu.keyId) : undefined;
  return (
    <UiCtx.Provider value={ui}>
      <DsScope className={cx("km-page", className)} tooltips={tooltips}>
        <IconDefs />
        <div className="km-page__head">
          <header className="km-heading">
            <span className="km-heading__icon" aria-hidden="true"><Keyboard /></span>
            <div style={{ minWidth: 0 }}>
              <h1>Keyboard Mapping</h1>
              <p>Configure and review your keyboard bindings.</p>
            </div>
          </header>
          <KeyboardMappingTabs active={tab} onChange={(t) => goTab(t)} />
        </div>
        <div className="km-page__scroll">
          <div className="km-page__panel" role="tabpanel" id={panelId(tab)} aria-labelledby={tabId(tab)}>
            {tab === "keyboard" && <KeyboardTab />}
            {tab === "bindings" && <ActionsBindingsTab />}
            {tab === "profiles" && <ProfilesTab />}
            {tab === "import" && <ImportScanTab />}
          </div>
        </div>

        {dialog?.kind === "rebind" && <RebindDialog actionId={dialog.actionId} onClose={closeDialog} />}
        {dialog?.kind === "assignKey" && <AssignKeyDialog keyCode={dialog.keyCode} onClose={closeDialog} />}
        {dialog?.kind === "editItem" && <EditItemDialog slot={dialog.slot} onClose={closeDialog} />}
        {dialog && ["create", "duplicate", "delete", "export", "importJson", "saveAsNew"].includes(dialog.kind) &&
          <ProfileDialogs dialog={dialog} onClose={closeDialog} />}
        <UnsavedChangesDialog />
        {menu && (
          <KeyMenu menu={menu} onClose={closeMenu}
            onInspect={() => dispatch({ type: "selectKey", keyCode: menu.keyId })}
            onEdit={() => {
              const b = menuKey?.bindings[0];
              setDialog(b ? { kind: "rebind", actionId: b.actionId } : { kind: "assignKey", keyCode: menu.keyId });
            }}
            onClear={() => menuKey?.bindings.forEach((b) => dispatch({ type: "assign", actionId: b.actionId, keyCode: null }))} />
        )}
        {headerSlot && createPortal(<HeaderControls />, headerSlot)}
        <ToastStack items={state.toasts} onDismiss={dismiss} />
      </DsScope>
    </UiCtx.Provider>
  );
}
