/* PREVIEW ONLY: a fixture application shell for visual testing. It does not replace or change the real app shell
   (src/App.tsx). The sidebar uses the real app's navigation labels (src/screens/index.tsx NAV + SETTINGS_NAV, copied
   here so the preview does not load production screens). The header says that the data is mock data and lets a
   reviewer pick a named state (spec revision 3, 7.7) and the mock bot's answers for Save and the game picture. */
import { useEffect, useState } from "react";
import {
  Activity, Bell, Ghost, Keyboard, LayoutDashboard, Map, MonitorDot, PanelLeftClose, PanelLeftOpen, Save, ScrollText, Settings, Swords,
  type LucideIcon,
} from "lucide-react";
import { DsScope } from "@/components/ui/ds-scope";
import { tip } from "@/components/ui/ds-context";
import { NavItem } from "@/components/ui/nav-item";
import { ProductMark } from "@/components/ui/product-mark";
import { SelectInput } from "@/components/ui/select";
import { PRODUCT_NAME } from "@/lib/brand";
import { KeyboardMappingPage } from "../KeyboardMappingPage";
import { type PreviewFixture, PREVIEW_STATES } from "./fixtures";
import { MOCK_SAVES, type MockPicture, type MockSave } from "./mockData";
import { WizardKeysPreview } from "./WizardKeysPreview";
import "./preview.css";

/** the mock bot's answers for the interactive Save and import (header selects) */
export const previewModes: { save: MockSave; picture: MockPicture } = { save: "verified", picture: "ok" };

const NAV: { key: string; icon: LucideIcon; label: string }[] = [
  { key: "dashboard", icon: LayoutDashboard, label: "Dashboard" },
  { key: "keyboard-mapping", icon: Keyboard, label: "Keyboard Mapping" },
  { key: "farming", icon: Swords, label: "Farming" },
  { key: "monsters", icon: Ghost, label: "Monsters" },
  { key: "maps", icon: Map, label: "Maps & Calibration" },
  { key: "alerts", icon: Bell, label: "Alerts" },
  { key: "logs", icon: ScrollText, label: "Logs" },
  { key: "diagnostics", icon: Activity, label: "Diagnostics" },
];
const SETTINGS = { key: "settings", icon: Settings, label: "Settings" };
const PICTURES: { value: MockPicture; label: string }[] = [
  { value: "ok", label: "Picture: suggestions" }, { value: "not-found", label: "Picture: window not found" },
];

function useWidth() {
  const [w, setW] = useState(() => window.innerWidth);
  useEffect(() => {
    const on = () => setW(window.innerWidth);
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  return w;
}

export function PreviewShell({ fixture }: { fixture: PreviewFixture }) {
  const width = useWidth();
  const [wide, setWide] = useState(true);
  const [narrowOpen, setNarrowOpen] = useState(false);
  const [save, setSave] = useState(previewModes.save);
  const [picture, setPicture] = useState(previewModes.picture);
  const narrow = width < 900;
  const collapsed = narrow ? !narrowOpen : !wide;
  const toggle = () => (narrow ? setNarrowOpen(!narrowOpen) : setWide(!wide));
  const go = (name: string) => { window.location.search = `?state=${name}`; };
  const item = (n: { key: string; icon: LucideIcon; label: string }) => {
    const active = n.key === (fixture.view === "wizard" ? "maps" : "keyboard-mapping");
    return (
      <li key={n.key}>
        <NavItem icon={n.icon} label={n.label} active={active} href={active ? "#" : undefined} disabled={!active} collapsed={collapsed}
          tip={collapsed ? n.label : active ? null : `${n.label} (not part of this preview)`} onClick={(e) => e.preventDefault()} />
      </li>
    );
  };
  return (
    <DsScope className="kmp-shell" data-collapsed={collapsed}>
      <aside className="kmp-sidebar" aria-label="Application navigation">
        <div className="kmp-logo">
          <span className="kmp-logo__mark"><ProductMark /></span>
          <span className="kmp-logo__name">{PRODUCT_NAME}</span>
        </div>
        <nav><ul className="kmp-nav">{NAV.map(item)}</ul></nav>
        <div className="kmp-sidebar__bottom">
          <hr className="kmp-divider" />
          <ul className="kmp-nav">{item(SETTINGS)}</ul>
          <NavItem icon={collapsed ? PanelLeftOpen : PanelLeftClose} label={collapsed ? "Expand" : "Collapse"} className="kmp-collapse" collapsed={collapsed}
            onClick={toggle} aria-expanded={!collapsed} tip={collapsed ? "Expand the sidebar" : "Collapse the sidebar"} />
        </div>
      </aside>
      <div className="kmp-main">
        <header className="kmp-header">
          <div className="kmp-header__left">
            <span className="kmp-chip kmp-chip--demo" {...tip("Mock data for this preview: no bot and no game are connected")}>Preview: mock data</span>
            <SelectInput label="Preview state" className="kmp-header__state" value={fixture.name} onChange={go}
              options={PREVIEW_STATES.map((s) => ({ value: s, label: `State: ${s}` }))} />
          </div>
          <div className="kmp-header__right">
            <SelectInput label="The mock bot's answer to Save" icon={Save} className="kmp-header__mode" value={save}
              onChange={(v) => { previewModes.save = v as MockSave; setSave(v as MockSave); }} options={MOCK_SAVES} />
            <SelectInput label="The mock game picture" icon={MonitorDot} className="kmp-header__mode" value={picture}
              onChange={(v) => { previewModes.picture = v as MockPicture; setPicture(v as MockPicture); }} options={PICTURES} />
          </div>
        </header>
        <main className="kmp-content">
          {fixture.view === "wizard" ? <WizardKeysPreview confirmNext={fixture.confirmNext} /> : <KeyboardMappingPage tooltips={false} />}
        </main>
      </div>
    </DsScope>
  );
}
