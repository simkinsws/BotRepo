/* The page-state messages of spec revision 3, 7.5 (loading, no map, running, keys unreadable, per-map keys,
   calibration changed, out of date) and the save messages of 5.4 / 5.5, above the keyboard. Words only from the
   spec; the save texts come from saveFlow.outcomeText so the page and the tests agree. */
import type { ReactNode } from "react";
import { CircleAlert, CircleCheck, Hourglass, Info, MapPinOff, Play, RefreshCw, TriangleAlert, UserRound, type LucideIcon } from "lucide-react";
import { AlertBanner } from "@/components/ui/feedback";
import { Button } from "@/components/ui/button";
import { cx } from "@/components/ui/ds-context";
import { useKeys } from "../state/keysPageStore";
import { type Tone, outcomeText } from "../state/saveFlow";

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
  const out: ReactNode[] = [];
  if (!page.loaded) {
    out.push(<Banner key="loading" tone="info" icon={Hourglass}>Waiting for the bot's data...</Banner>);
    return <div className="km-banners">{out}</div>;
  }
  if (!page.mapOpen) {
    out.push(<Banner key="map" tone="info" icon={MapPinOff} title="Open your map first">
      Your saved keys are shown; changing and saving them needs an open map in MS Farm Bot.</Banner>);
  }
  if (page.running) {
    out.push(<Banner key="run" tone="warning" icon={Play} title="Farming is running">
      The keys cannot be changed while the bot farms. Stop farming to change them.</Banner>);
  }
  if (d.outOfDate) out.push(<Banner key="old" tone="danger" title="Out of date">This page is out of date: close and reopen it.</Banner>);
  if (save.phase === "checking") {
    const t = outcomeText({ kind: "no_answer" });
    out.push(<Banner key="save" tone={t.tone} icon={RefreshCw} title={t.title}>{t.text}</Banner>);
  } else if (save.phase === "done") {
    const t = outcomeText(save.outcome);
    out.push(<Banner key="save" tone={t.tone} title={t.title}
      action={t.action === "load" ? <Button size="sm" icon={RefreshCw} onClick={loadSaved}>Load the saved keys</Button> : undefined}>
      {t.text}</Banner>);
  }
  if (saved.rev === -1) {
    out.push(<Banner key="bad" tone="danger" title="Saved keys unreadable">
      Your saved keys could not be read; farming will not start. Reset to defaults or correct the keys, then Save.</Banner>);
  }
  if (saved.rev === 0) {
    out.push(<Banner key="permap" tone="info" title="Not saved for your character yet">
      Taken from {saved.first_from ?? "your map"}. Saving makes them your character's keys for every map.
      {page.differing.length > 0 && <> After you save, these maps use these keys too: {page.differing.map((m) => `${m.map} (${m.keys})`).join(", ")}.</>}
    </Banner>);
  }
  if (saved.calibration_changed) {
    out.push(<Banner key="calib" tone="warning" icon={UserRound} title="Character calibrated again">
      Your character was calibrated again on {saved.calibration_changed}, after these keys were saved. If this is a different
      character, check the keys and Save. The previous keys are kept in the calibration backup.</Banner>);
  }
  return out.length ? <div className="km-banners">{out}</div> : null;
}
