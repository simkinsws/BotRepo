/* The app shell: phase (account / map chooser / main), window layout (Full / Compact / Mini), sidebar navigation, the
   modal and the toasts. All data comes from the bridge (src/bridge); nothing here decides what the bot may do (the
   account phase and the farm start are decided in Python).
   Visual shell (owner specification 2026-12-09, styles/appShell.css): the design-system tokens on the shell's own
   elements; ONE DsScope, around the sidebar's brand and navigation only (shared NavItem, one tooltip layer). The screens,
   the header's status and emergency-stop controls, the account panel and the dashboards keep their own markup.
   The Dashboard and the Mini have ONE emergency stop, in their own control area (owner specification 2026-12-09, A.5):
   on them the header shows the update age and the F12 notice without a button. Every other screen, the waiting page
   and every dialog keep their own Emergency stop. */
import { useEffect, useState, type ComponentType } from "react";
import { Info, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { CtlCtx, EstopBar, EstopButton, F12Hint, F12_TEXT, ResetEstopButton, makeCtl } from "@/components/controls";
import { Dot, TONE_TEXT } from "@/components/common";
import { PromptHost } from "@/components/PromptHost";
import { Toaster } from "@/components/Toaster";
import { FreshPill, MapPreviewCard, StaleBanner, freshness } from "@/components/status";
import { DsScope } from "@/components/ui/ds-scope";
import { NavItem } from "@/components/ui/nav-item";
import { ProductMark } from "@/components/ui/product-mark";
import { useApp, useMapPicture, useNow, usePages, useSnapshot, useWindowSize } from "@/bridge/hooks";
import type { AppInfo, ReceivedSnapshot } from "@/bridge/types";
import { PRODUCT_NAME } from "@/lib/brand";
import { cn } from "@/lib/utils";
import "./styles/appShell.css";
import AccountScreens, { AccountPanel } from "./screens/account";
import { MapChooser } from "./screens/chooser";
import { DASHBOARD_SUBTITLE, DASHBOARD_TITLE, Dashboard } from "./screens/dashboard";
import { fromSnapshot, gameFooter } from "./screens/dashboard-model";
import { MiniView } from "./screens/mini";
import { SCREENS, SETTINGS_NAV, Screen, devOnly, isScreen, navFor, type PageKey } from "./screens";
import { HistoryScreen } from "./screens/history/HistoryScreen";
import Onboarding from "./screens/onboarding";

/* Extension point for the calibration / monster wizard screens (webui/src/screens/calibration/index.tsx, optional):
   its default export is mounted once at the app root, in both phases. It subscribes to its own channels. */
const plugins = import.meta.glob<{ default?: ComponentType }>("./screens/calibration/index.tsx", { eager: true });
const Plugin = Object.values(plugins)[0]?.default ?? null;
/* The same pattern for the update notice (webui/src/screens/update/index.tsx, optional; channel "update"). */
const updatePlugins = import.meta.glob<{ default?: ComponentType }>("./screens/update/index.tsx", { eager: true });
const UpdatePlugin = Object.values(updatePlugins)[0]?.default ?? null;

function Waiting() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-4 text-[14px] text-muted">
      <span>Waiting for the bot's status...</span>
      <EstopButton small label="Emergency stop (F12)" />
    </div>
  );
}

/* Shown below the modal: the emergency stop stays reachable while a question is open. */
function ModalFooter({ latched }: { latched: boolean }) {
  return (
    <div className="flex items-center justify-end gap-2">
      <span className="flex min-w-0 items-center gap-1.5 text-[12px] font-medium text-warning"><Info className="size-3.5 shrink-0" /><span>{F12_TEXT}</span></span>
      {latched ? <ResetEstopButton small label="Reset e-stop" className="shrink-0" /> : <EstopButton small className="shrink-0" />}
    </div>
  );
}

function Main({ snap, app }: { snap: ReceivedSnapshot; app: AppInfo | null }) {
  const params = new URLSearchParams(window.location.search);
  const pages = usePages(); const mapData = useMapPicture();
  const now = useNow(500);                                       // page-side watchdog: no snapshot = no heartbeat
  const [chosen, setPage] = useState<PageKey>(() => { const p = params.get("page") ?? "dashboard"; return isScreen(p) ? p : "dashboard"; });
  const size = useWindowSize();
  // Full >= 1100 px wide; Compact for a window next to the game; Mini for a small always-visible monitor window
  const layout: "full" | "compact" | "mini" = size.w < 520 || size.h < 360 ? "mini" : size.w < 1100 ? "compact" : "full";
  const [collapsed, setCollapsed] = useState<boolean | null>(null);          // null = follow the layout
  const expanded = collapsed === null ? layout === "full" : !collapsed;
  const fresh = freshness(snap, now); const stale = fresh?.text ?? null;
  const model = fromSnapshot(snap);
  const lab = snap.lab || !!app?.lab;
  // F-13: the customer build - Smart Patrol only, no FarmLoop edges. Fail closed: until the app info says development
  // (release false), the mode selector and the farming-area screen stay hidden.
  const release = app?.customerPresentation === true || app?.release === true;
  const page: PageKey = release && devOnly(chosen) ? "dashboard" : chosen;     // customer presentation hides developer-only pages
  const changeMap = app?.phase === "main" || snap.change_map;
  const latched = !!snap.view.estop;
  const silentMs = Math.max(0, now - snap.recv);

  useEffect(() => {          // latency record: [seq, built by Python, received, painted, changed] (wall clock ms)
    requestAnimationFrame(() => setTimeout(() => {
      const p = (window as unknown as { __msbotPaint?: number[][] }).__msbotPaint;
      if (!p) return;
      p.push([snap.seq, snap.wall_ms, snap.recv, Date.now(), snap.changed ? 1 : 0]);
      if (p.length > 40000) p.splice(0, 20000);
    }, 0));
  }, [snap]);

  if (layout === "mini") return <MiniView s={model} snap={snap} stale={stale} fresh={fresh} />;
  // the shared design-system navigation item: the real page, the real page change, the collapsed rail (label = the
  // accessible name and, collapsed, the tooltip), aria-current on the active page
  const navItem = (n: { key: PageKey; icon: (ReturnType<typeof navFor>)[number]["icon"]; label: string }) => (
    <NavItem key={n.key} icon={n.icon} label={n.label} active={page === n.key} collapsed={!expanded} onClick={() => setPage(n.key)} />
  );
  const screen = page !== "dashboard" ? SCREENS[page] : null;
  // Keyboard Mapping draws its own title (the one h1), description and status, so the header does not repeat the title
  // and subtitle there; its editor scrolls its own body above its action bar, so the content region gives it a bounded
  // height instead of scrolling (spec 7), and its page ambient lights the main column in place of the shell's
  // (km-ambient-host, appShell.css)
  const keyboard = page === "keyboard";
  // Farming draws its own title and description too (0.1.6 Farming UI, M1); the header keeps its freshness pill and
  // Emergency stop
  const ownTitle = keyboard || page === "farming";
  // the Dashboard: its title in the header, the page ambient behind it, its own dimming of stale cards (never of its
  // control area), and its one Emergency stop at the bottom of its page instead of the header's
  const dashboard = !screen;
  // Session History (0.1.7): the Dashboard's design and width (its own content padding and page ambient); its data is
  // the history file, not the live status, so neither the freshness pill nor the stale dimming applies; the header keeps
  // the Dashboard's full F12 note and, like every other screen, an Emergency stop
  const history = page === "history";
  return (
    <div className="app-shell">
      {/* sidebar: expanded by default in Full, icon rail in Compact; the user can collapse / expand it at any size */}
      <aside className="app-shell__sidebar" data-collapsed={!expanded}>
        <DsScope className="app-shell__sidebar-scope">
          <div className="app-shell__brand">
            <span className="app-shell__brand-mark"><ProductMark /></span>
            <span className="app-shell__brand-name">{PRODUCT_NAME}</span>
          </div>
          <nav className="app-shell__nav">{navFor(release).map(navItem)}</nav>
          <div className="app-shell__sidebar-bottom">
            <hr className="app-shell__divider" />
            {navItem(SETTINGS_NAV)}
            <NavItem icon={expanded ? PanelLeftClose : PanelLeftOpen} label={expanded ? "Collapse" : "Expand"} collapsed={!expanded}
              tip={expanded ? "Collapse the sidebar" : "Expand the sidebar"} aria-expanded={expanded} onClick={() => setCollapsed(expanded)} />
          </div>
        </DsScope>
        {/* the account (email, status, trial time left, Log out) and the game connection: legacy components, outside the
            design-system scope; mounted always, shown in the expanded sidebar (appShell.css) */}
        <div className="app-shell__sidebar-info text-foreground">
          <AccountPanel />
          <div className="app-shell__connection-card">
            <Dot tone={gameFooter(snap).tone} />
            <div>
              <div className={cn("text-[12.5px] font-semibold", gameFooter(snap).tone === "idle" ? "text-muted" : TONE_TEXT[gameFooter(snap).tone])}>
                {gameFooter(snap).text}</div>
              <div className="text-[11px] text-faint">{app?.version ? `Version ${app.version}` : "Status from the bot"}</div>
            </div>
          </div>
        </div>
      </aside>

      <main className={cn("app-shell__main", (keyboard || dashboard || history) && "km-ambient-host")}>
        {/* data-estop-zone: a popover of a screen (Keyboard Mapping's item picker) never covers the header, so its
            Emergency stop and F12 notice stay visible and clickable */}
        <div className="app-shell__header" data-estop-zone="">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
            {!ownTitle && <h1 className="app-shell__header-title">{screen ? screen.title : DASHBOARD_TITLE}</h1>}
            {fresh && !history && <FreshPill f={fresh} />}
            <div className="ml-auto">{dashboard ? <F12Hint /> : history ? (
              <div className="flex min-w-0 flex-wrap items-center justify-end gap-2">
                <F12Hint />{latched ? <ResetEstopButton small label="Reset e-stop" className="shrink-0" /> : <EstopButton small className="shrink-0" />}
              </div>
            ) : <EstopBar latched={latched} />}</div>
          </div>
          {!ownTitle && <div className="app-shell__header-subtitle">{screen ? screen.subtitle : DASHBOARD_SUBTITLE}</div>}
          {stale && <StaleBanner text={stale} />}
        </div>
        {/* the one scrolling region of a screen; the screens keep the legacy text colour they inherited before. The
            backgrounds (the shell's ambient, Keyboard Mapping's page ambient) are outside the stale dimming, which applies
            to the content only, as before */}
        <div className={cn("app-shell__content text-foreground", keyboard && "app-shell__content--bounded")}>
          <div className={cn("app-shell__body", stale && !dashboard && !history && "opacity-45 grayscale")}>
            {history ? (
              <HistoryScreen compact={layout === "compact"} />
            ) : screen && isScreen(page) ? (
              <div className={cn("app-shell__page mx-auto flex max-w-[1400px] flex-col gap-3 px-3 pb-3 min-[1100px]:px-5 min-[1100px]:pb-5", !keyboard && "pt-3")}>
                <Screen k={page} pages={pages} nearby={model.tiles.find((t) => t.key === "monsters")?.value ?? null} lab={lab} changeMap={changeMap} release={release} go={setPage}
                  preview={<MapPreviewCard info={snap.map_preview} data={mapData} height={190} />}
                  bridge={[["Status updates", `#${snap.seq}`], ["Freshness", fresh ? fresh.kind : "-"],
                    ["Game picture age", snap.age_ms != null ? `${snap.age_ms} ms` : "-"], ["Last update", `${Math.round(silentMs / 100) / 10} s ago`]]} />
              </div>
            ) : (
              <Dashboard snap={snap} model={model} fresh={fresh} mapData={mapData} lab={lab} changeMap={changeMap}
                release={release} stale={!!stale} compact={layout === "compact"} />
            )}
          </div>
        </div>
      </main>
    </div>
  );
}

export default function App() {
  const app = useApp();
  const snap = useSnapshot();
  useEffect(() => { if (app?.title) document.title = app.title; }, [app?.title]);
  const choosing = app?.phase === "choose_map";
  const signin = app?.phase === "account";       // the account screens (sign in, trial); Python decides the phase
  const ctl = snap && !choosing ? makeCtl(snap) : null;
  return (
    <CtlCtx.Provider value={ctl}>
      <div id="app-main" className="h-full">
        {signin ? <AccountScreens /> : choosing ? <MapChooser app={app} /> : snap ? <Main snap={snap} app={app} /> : <Waiting />}
      </div>
      {/* the setup wizard (0.1.3 W2) shows over the page once the account allows a session; inert under a prompt */}
      <div id="app-plugins">{Plugin && <Plugin />}<Onboarding /></div>
      {/* the update notice and the toasts keep above the Dashboard's and the Mini's Emergency stop while either is shown
          (screens/dashboard/estop-lift.ts, dashboard.css: these two wrappers are how it finds them) */}
      {UpdatePlugin && <div id="app-update"><UpdatePlugin /></div>}
      <PromptHost footer={choosing ? undefined : <ModalFooter latched={!!snap?.view.estop} />} />
      <div id="app-toasts"><Toaster /></div>
    </CtlCtx.Provider>
  );
}
