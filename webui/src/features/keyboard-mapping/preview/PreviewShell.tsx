/* PREVIEW ONLY: a fixture application shell for visual testing (spec 5). It does not replace or change the real app
   shell (src/App.tsx). The sidebar uses the real app's navigation labels (src/screens/index.tsx NAV + SETTINGS_NAV,
   copied here so the preview does not load production screens) plus the selected Keyboard Mapping item. No version
   number, licence badge or window buttons; the header status chips are labelled demo data. */
import { useEffect, useRef, useState } from "react";
import {
  Activity, Bell, Ghost, Keyboard, LayoutDashboard, Map, PanelLeftClose, PanelLeftOpen, ScrollText, Settings, Swords,
  type LucideIcon,
} from "lucide-react";
import { KeyboardMappingPage } from "../KeyboardMappingPage";
import { ProductMark } from "../components/icons";
import { TooltipLayer } from "../components/overlays";
import { cx, tip } from "../components/primitives";
import { useKM } from "../state/keyboardMappingStore";
import "./preview.css";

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

function useWidth() {
  const [w, setW] = useState(() => window.innerWidth);
  useEffect(() => {
    const on = () => setW(window.innerWidth);
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  return w;
}

export function PreviewShell() {
  const { state, dispatch } = useKM();
  const width = useWidth();
  const [narrowOpen, setNarrowOpen] = useState(false);
  const narrow = width < 900;
  const collapsed = narrow ? !narrowOpen : state.isSidebarCollapsed;           // local UI state only
  const toggle = () => (narrow ? setNarrowOpen(!narrowOpen) : dispatch({ type: "sidebar", collapsed: !state.isSidebarCollapsed }));
  const root = useRef<HTMLDivElement>(null);
  const [slot, setSlot] = useState<HTMLDivElement | null>(null);
  const item = (n: { key: string; icon: LucideIcon; label: string }) => {
    const active = n.key === "keyboard-mapping";
    return (
      <li key={n.key}>
        <a href={active ? "#" : undefined} className="kmp-nav__item" aria-current={active ? "page" : undefined}
          aria-disabled={active ? undefined : "true"} {...tip(collapsed ? n.label : active ? null : `${n.label} (not part of this preview)`)}
          onClick={(e) => e.preventDefault()}>
          <n.icon aria-hidden="true" />
          <span className="kmp-nav__label">{n.label}</span>
        </a>
      </li>
    );
  };
  return (
    <div ref={root} className={cx("km-root", "kmp-shell")} data-collapsed={collapsed}>
      <aside className="kmp-sidebar" aria-label="Application navigation">
        <div className="kmp-logo">
          <span className="kmp-logo__mark"><ProductMark /></span>
          <span className="kmp-logo__name">MS Farm Bot</span>
        </div>
        <nav><ul className="kmp-nav">{NAV.map(item)}</ul></nav>
        <div className="kmp-sidebar__bottom">
          <hr className="kmp-divider" />
          <ul className="kmp-nav">{item(SETTINGS)}</ul>
          <button type="button" className="kmp-nav__item kmp-collapse" onClick={toggle} aria-expanded={!collapsed}
            {...tip(collapsed ? "Expand the sidebar" : "Collapse the sidebar")}>
            {collapsed ? <PanelLeftOpen aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
            <span className="kmp-nav__label">Collapse</span>
          </button>
        </div>
      </aside>
      <div className="kmp-main">
        <header className="kmp-header">
          <div className="kmp-header__left">
            <span className="kmp-chip kmp-chip--demo" {...tip("Fixture data for this preview: no engine is connected")}>Demo data</span>
            <span className="kmp-chip" {...tip("Demonstration status, not a real engine state")}><span className="kmp-dot" />Engine: demo idle</span>
          </div>
          <div className="kmp-header__right" ref={setSlot} />
        </header>
        <main className="kmp-content">
          <KeyboardMappingPage tooltips={false} headerSlot={slot} />
        </main>
      </div>
      <TooltipLayer root={root} />
    </div>
  );
}
