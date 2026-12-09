/* The app shell: phase (account / map chooser / main), window layout (Full / Compact / Mini), sidebar navigation, the
   modal and the toasts. All data comes from the bridge (src/bridge); nothing here decides what the bot may do (the
   account phase and the farm start are decided in Python). */
import { useEffect, useState, type ComponentType } from "react";
import { Info, PanelLeftClose, PanelLeftOpen, Swords } from "lucide-react";
import { CtlCtx, EstopBar, EstopButton, F12_TEXT, ResetEstopButton, makeCtl } from "@/components/controls";
import { Dot } from "@/components/common";
import { PromptHost } from "@/components/PromptHost";
import { Toaster } from "@/components/Toaster";
import { FreshPill, MapPreviewCard, StaleBanner, freshness } from "@/components/status";
import { useApp, useMapPicture, useNow, usePages, useSnapshot, useWindowSize } from "@/bridge/hooks";
import type { AppInfo, ReceivedSnapshot } from "@/bridge/types";
import { cn } from "@/lib/utils";
import AccountScreens, { AccountPanel } from "./screens/account";
import { MapChooser } from "./screens/chooser";
import { CompactDashboard, FullDashboard } from "./screens/dashboard";
import { fromSnapshot, mapText } from "./screens/dashboard-model";
import { MiniView } from "./screens/mini";
import { NAV, SCREENS, SETTINGS_NAV, Screen, isScreen, type PageKey } from "./screens";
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
      <span className="flex min-w-0 items-center gap-1.5 truncate text-[12px] font-medium text-warning"><Info className="size-3.5 shrink-0" /><span className="truncate">{F12_TEXT}</span></span>
      {latched ? <ResetEstopButton small label="Reset e-stop" className="shrink-0" /> : <EstopButton small className="shrink-0" />}
    </div>
  );
}

function Main({ snap, app }: { snap: ReceivedSnapshot; app: AppInfo | null }) {
  const params = new URLSearchParams(window.location.search);
  const pages = usePages(); const mapData = useMapPicture();
  const now = useNow(500);                                       // page-side watchdog: no snapshot = no heartbeat
  const [page, setPage] = useState<PageKey>(() => { const p = params.get("page") ?? "dashboard"; return isScreen(p) ? p : "dashboard"; });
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
  const release = app?.release !== false;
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

  if (layout === "mini") return <MiniView s={model} mapShort={mapText(snap).mapShort} stale={stale} fresh={fresh} />;
  const navBtn = (n: { key: PageKey; icon: typeof Swords; label: string }) => (
    <button key={n.key} onClick={() => setPage(n.key)} title={n.label} aria-current={page === n.key ? "page" : undefined}
      className={cn("flex h-10 items-center gap-3 rounded-lg px-3 text-[14px] text-muted transition-colors hover:bg-card hover:text-foreground",
        page === n.key && "bg-primary/12 text-foreground ring-1 ring-primary/35")}>
      <n.icon className={cn("size-[18px] shrink-0", page === n.key && "text-primary")} />
      {expanded && <span className="truncate">{n.label}</span>}
    </button>
  );
  const screen = page !== "dashboard" ? SCREENS[page] : null;
  // Keyboard Mapping draws its own title (the one h1), description and status, and its page ambient fills this
  // scroll container (km-ambient-host), so the header does not repeat the title and subtitle there
  const ownHeading = page === "keyboard";
  return (
    <div className="flex h-full min-h-0">
      {/* sidebar: expanded by default in Full, icon rail in Compact; the user can collapse / expand it at any size */}
      <aside className={cn("flex shrink-0 flex-col border-r border-border bg-sidebar transition-[width]", expanded ? "w-[224px]" : "w-16")}>
        <div className={cn("flex items-center gap-3 py-4", expanded ? "px-4" : "px-3")}>
          <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary text-white shadow-[0_4px_14px_rgba(59,130,246,0.35)]">
            <Swords className="size-5" />
          </div>
          {expanded && <div className="min-w-0">
            <div className="text-[15px] font-bold">MS Farm Bot</div>
            <div className="text-xs text-muted">MapleStory farming</div>
          </div>}
        </div>
        <nav className="mt-2 flex flex-col gap-1 px-2">{NAV.map(navBtn)}</nav>
        <div className="mt-auto flex flex-col gap-1 px-2 pb-3">
          {navBtn(SETTINGS_NAV)}
          <button className="flex h-10 items-center gap-3 rounded-lg px-3 text-[14px] text-muted hover:bg-card"
            title={expanded ? "Collapse the sidebar" : "Expand the sidebar"} onClick={() => setCollapsed(expanded)}>
            {expanded ? <PanelLeftClose className="size-[18px] shrink-0" /> : <PanelLeftOpen className="size-[18px] shrink-0" />}
            {expanded && <span>Collapse</span>}
          </button>
          {/* the account (email, status, trial time left, Log out); mounted always, shown in the expanded sidebar */}
          <AccountPanel className={cn("mt-1", !expanded && "hidden")} />
          <div className={cn("mt-1 items-center gap-3 rounded-lg border border-border bg-card px-3 py-2.5", expanded ? "flex" : "hidden")}>
            <Dot tone={snap.view.capturing ? "ok" : "idle"} />
            <div>
              <div className={cn("text-[12.5px] font-semibold", snap.view.capturing ? "text-success" : "text-muted")}>
                Game: {snap.view.capturing ? "Connected" : "Not connected"}</div>
              <div className="text-[11px] text-faint">{app?.version ? `Version ${app.version}` : "Live from the bot"}</div>
            </div>
          </div>
        </div>
      </aside>

      <main className={cn("min-w-0 flex-1 overflow-y-auto", ownHeading && "km-ambient-host")}>
        {(screen || stale) && (
          <div className="sticky top-0 z-10 flex flex-col gap-2 bg-background/95 px-3 pb-2 pt-3 min-[1100px]:px-5">
            {screen && (
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
                {!ownHeading && <h1 className={cn("font-bold leading-tight tracking-tight", layout === "full" ? "text-[26px]" : "text-[19px]")}>{screen.title}</h1>}
                {fresh && <FreshPill f={fresh} />}
                <div className="ml-auto"><EstopBar latched={latched} /></div>
              </div>
            )}
            {stale && <div className="flex flex-wrap items-start gap-2">
              <div className="min-w-0 flex-1"><StaleBanner text={stale} /></div>
              {!screen && <EstopBar latched={latched} />}
            </div>}
          </div>
        )}
        <div className={cn(stale && "opacity-45 grayscale")}>
          {screen && isScreen(page) ? (
            <div className="mx-auto flex max-w-[1400px] flex-col gap-3 px-3 pb-3 min-[1100px]:px-5 min-[1100px]:pb-5">
              {!ownHeading && <div className="text-[13px] text-muted">{screen.subtitle}</div>}
              <Screen k={page} pages={pages} nearby={model.tiles.find((t) => t.key === "monsters")?.value ?? null} lab={lab} changeMap={changeMap} release={release}
                preview={<MapPreviewCard info={snap.map_preview} data={mapData} height={190} />}
                bridge={[["Status updates", `#${snap.seq}`], ["Freshness", fresh ? fresh.kind : "-"],
                  ["Game picture age", snap.age_ms != null ? `${snap.age_ms} ms` : "-"], ["Last update", `${Math.round(silentMs / 100) / 10} s ago`]]} />
            </div>
          ) : layout === "compact" ? (
            <CompactDashboard snap={snap} model={model} fresh={fresh} mapData={mapData} lab={lab} changeMap={changeMap}
              release={release} />
          ) : (
            <FullDashboard snap={snap} model={model} fresh={fresh} mapData={mapData} lab={lab} changeMap={changeMap}
              release={release} />
          )}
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
      {UpdatePlugin && <div id="app-update"><UpdatePlugin /></div>}
      <PromptHost footer={choosing ? undefined : <ModalFooter latched={!!snap?.view.estop} />} />
      <Toaster />
    </CtlCtx.Provider>
  );
}
