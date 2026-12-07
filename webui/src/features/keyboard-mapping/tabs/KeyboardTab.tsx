/* Tab 1, Keyboard (spec 7; references 01 and 02). DOM order follows the compact flow (toolbar, keyboard, inspector,
   hotbar, import); the desktop grid places the inspector in the right column. */
import { useCallback } from "react";
import { FlaskConical, ImageUp, Info, ScanLine, Upload } from "lucide-react";
import { ActionBindingsPanel } from "../components/ActionBindingsPanel";
import { HotbarPreview } from "../components/HotbarPreview";
import { KeyboardBoard } from "../components/KeyboardBoard";
import { KeyboardLegend } from "../components/KeyboardLegend";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ProfileToolbar } from "../components/ProfileToolbar";
import { useKM } from "../state/keyboardMappingStore";
import { useUi } from "../ui";

export function KeyboardTab() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const onSelect = useCallback((keyCode: string) => dispatch({ type: "selectKey", keyCode }), [dispatch]);
  const onMenu = useCallback((keyId: string, x: number, y: number) => ui.openKeyMenu(keyId, x, y), [ui]);
  return (
    <div className="km-kb-grid">
      <ProfileToolbar />
      <Card as="section" className="km-area-board" aria-label="Keyboard">
        <KeyboardBoard keys={d.keys} selected={state.selectedKeyCode} onSelect={onSelect} onMenu={onMenu}
          label="Keyboard: select a key to inspect it; right-click for options" />
        <KeyboardLegend />
      </Card>
      <ActionBindingsPanel />
      <Card as="section" className="km-area-hotbar km-hotbar-card" aria-labelledby="km-hotbar-title">
        <CardHeader icon={FlaskConical} iconTone="secondary" id="km-hotbar-title" title="Hotbar Preview"
          className="km-hotbar-card__head" actions={<span className="km-small">What the draft assigns to keys 1–0.</span>} />
        <HotbarPreview bindings={d.draft.bindings} size="wide" />
        <div className="km-hotbar-help">
          <div className="km-hotbar-help__title"><Info aria-hidden="true" />Hotbar Tip</div>
          Each slot shows the action bound to its key. The in-game hotbar position never proves which key a slot uses.
        </div>
        <p className="km-hotbar-note">Each slot shows the action bound to its key; the in-game slot position never proves the key.</p>
      </Card>
      <Card as="section" className="km-area-import km-import-card" aria-labelledby="km-import-title">
        <ImageUp className="km-import-card__icon" aria-hidden="true" />
        <div className="km-import-card__text">
          <h3 id="km-import-title">Import Keyboard Screenshot</h3>
          <p>Review bindings from a locally selected image.</p>
        </div>
        <div className="km-import-card__buttons">
          <Button variant="primary" icon={Upload} size="lg" onClick={() => ui.goTab("import", { pickFile: true })}>Import Screenshot</Button>
          <Button size="lg" icon={ScanLine} tip="Opens Import / Scan with the labelled demonstration items. No recognition runs in this prototype."
            onClick={() => { if (!state.detected.length) dispatch({ type: "detected/load" }); ui.goTab("import"); }}>Review Demo Items</Button>
        </div>
      </Card>
    </div>
  );
}
