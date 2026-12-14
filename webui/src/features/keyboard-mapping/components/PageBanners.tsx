/* The page-state messages of spec revision 3.3, 7.5 (loading, no map, running, no character profile, keys unreadable,
   items unreadable, items no longer available, per-map keys, calibration changed, out of date) and the save messages of
   5.4 / 5.5, above the keyboard. Each is one short line
   with the action it needs (the spec's meaning, shortened for the page); longer details open on request. The save
   texts come from saveKeys.outcomeText so the page and the tests agree. */
import { useState, type ReactNode } from "react";
import {
  Ban, ChevronDown, ChevronUp, CircleAlert, CircleCheck, Hourglass, Info, MapPinOff, Play, RefreshCw, TriangleAlert, UserRound, type LucideIcon,
} from "lucide-react";
import { AlertBanner } from "@/components/ui/feedback";
import { Button } from "@/components/ui/button";
import { cx } from "@/components/ui/ds-context";
import { PRODUCT_NAME } from "@/lib/brand";
import { calibrationTime, codeText } from "../state/characterKeys";
import { useKeys } from "../state/keysPageStore";
import { type Tone, outcomeText } from "../state/saveKeys";

const TONE_ICON: Record<Tone, LucideIcon> = { success: CircleCheck, warning: TriangleAlert, danger: CircleAlert, info: Info };

function Banner({ tone, icon, title, children, action, live }: {
  tone: Tone; icon?: LucideIcon; title?: string; children: ReactNode; action?: ReactNode; live?: "alert" | "status";
}) {
  // the design system has no success banner: a success message is an accent banner with the success colours (module CSS)
  const ds = tone === "success" ? "accent" : tone;
  return (
    <AlertBanner tone={ds} icon={icon ?? TONE_ICON[tone]} role={live ?? (tone === "danger" ? "alert" : "status")}
      className={cx("km-banner", tone === "success" && "km-banner--success")}>
      <span className="km-banner__text">{title && <span className="km-banner__title">{title}. </span>}{children}</span>
      {action && <span className="km-banner__action">{action}</span>}
    </AlertBanner>
  );
}

export function PageBanners() {
  const { state, d, loadSaved } = useKeys();
  const { page, saved, save } = state;
  const [maps, setMaps] = useState(false);
  const out: ReactNode[] = [];
  if (!page.loaded) {
    out.push(<Banner key="loading" tone="info" icon={Hourglass}>Waiting for the bot's data...</Banner>);
    return <div className="km-banners">{out}</div>;
  }
  if (!page.mapOpen) {
    out.push(<Banner key="map" tone="info" icon={MapPinOff} title="Open your map first">
      Your saved keys are shown; editing needs an open map in {PRODUCT_NAME}.</Banner>);
  }
  if (page.running) {
    out.push(<Banner key="run" tone="warning" icon={Play} title="Farming is running">
      Editing is temporarily unavailable. Stop farming to change your keys.</Banner>);
  }
  if (d.outOfDate) out.push(<Banner key="old" tone="danger" title="Out of date">This page is out of date: close and reopen it.</Banner>);
  if (save.phase === "checking") {
    const t = outcomeText({ kind: "check", why: "unknown" });
    out.push(<Banner key="save" tone={t.tone} icon={RefreshCw}>{t.text}</Banner>);
  } else if (save.phase === "done") {
    const t = outcomeText(save.outcome);
    out.push(<Banner key="save" tone={t.tone}
      action={t.action === "load" ? <Button size="sm" icon={RefreshCw} onClick={loadSaved}>Load the saved keys</Button> : undefined}>
      {t.text}</Banner>);
  }
  if (!page.profile) {
    out.push(<Banner key="profile" tone="warning" icon={UserRound}>
      This data folder has no character profile yet. Until it has one, each map keeps its own keys.</Banner>);
  }
  if (saved.rev === -1) {
    out.push(<Banner key="bad" tone="danger" title="Saved keys unreadable">
      Your saved keys could not be read; farming will not start. Reset to defaults or correct the keys, then Save.</Banner>);
  }
  if (saved.items_unreadable) {
    out.push(<Banner key="items" tone="warning">Your labels could not be read; the next Save replaces them.</Banner>);
  }
  if (d.unavailable.length) {
    const n = d.unavailable.length;
    const where = d.unavailable.map((g) => (g.why === "key" ? `${g.code} (not on this keyboard)` : codeText(g.code))).join(", ");
    out.push(<Banner key="gone" tone="info" icon={Ban}>
      {n === 1 ? `Your label on ${where} is no longer available` : `${n} of your labels are no longer available (${where})`}:
      the next Save drops {n === 1 ? "it" : "them"}.</Banner>);
  }
  if (saved.rev === 0 && page.profile) {
    const n = page.differing.length;
    out.push(<Banner key="permap" tone="info" title="Not saved for your character yet"
      action={n > 0 ? <Button size="sm" variant="ghost" icon={maps ? ChevronUp : ChevronDown} aria-expanded={maps}
        onClick={() => setMaps(!maps)}>{maps ? "Hide the maps" : `${n} other map${n === 1 ? "" : "s"} change`}</Button> : undefined}>
      {/* 0.1.6 key scope P1: the map by its name (keys.state first_from_text); the stored label only without it (round 4
          N-k: "defaults" in words) */}
      These keys come from {saved.first_from_text ?? (saved.first_from === "defaults" ? "the default keys" : saved.first_from) ?? "your map"}. Save to use them on every map.
      {maps && n > 0 && <span className="km-banner__detail">After you save, these maps use these keys too: {page.differing.map((m) => `${m.map} (${m.keys})`).join(", ")}.</span>}
    </Banner>);
  }
  if (saved.calibration_changed) {
    // the time from keys.state's calibrated_at, written as Python's readiness text writes it; left out when unknown
    const when = calibrationTime(saved.calibrated_at);
    out.push(<Banner key="calib" tone="warning" icon={UserRound} title={`Character calibrated again${when ? ` on ${when}` : ""}`}>
      If this is a different character, check the keys, then Save. The previous keys stay in the calibration backup.</Banner>);
  }
  return out.length ? <div className="km-banners">{out}</div> : null;
}
