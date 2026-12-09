/* The update card's presentation (DS1, release 0.1.4 update page: UP-1 size, UP-2 notes, the install steps as the
   updater reports them, UP-4 failures). Pure presentation: it shows the Notice the model derives from Python's payload
   and calls onAction; it sends nothing itself. index.tsx (the bridge, the confirmation, the countdown) and the
   isolated preview (preview/, fixture data only) both render it.
   - A DsScope of its own (tooltips off: the card has none). Visual values come from the design-system tokens only
     (update.css, every rule an .up-* class; tests/design-system.test.ts).
   - Only measured progress is shown as a number: the download's share of the signed size. The check and the install
     are named steps without a percentage; "installed" only once Python reports "ready" (after the update core switched
     to the new version); "updated" (every step done) only once the new version reported its readiness. */
import type { Ref } from "react";
import { ArrowRight, Circle, CircleAlert, CircleCheck, Download, HardDriveDownload, Loader2, PackageCheck, RefreshCw,
  RotateCw, ShieldCheck, TriangleAlert, Undo2, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, type CardIconTone } from "@/components/ui/card";
import { DsScope } from "@/components/ui/ds-scope";
import { closing, restarts, type Notice, type NoticeAction, type Step, type UpdateInfo } from "./model";
import { ReleaseNotes } from "./notes-view";
import "./update.css";

const ICON_TONE: Record<Notice["tone"], CardIconTone> = { info: "accent", ok: "success", warn: "warning", bad: "danger" };

function headerIcon(u: UpdateInfo, n: Notice): LucideIcon {
  if (u.state === "failed") return u.error?.code === "rolled_back" ? Undo2 : n.tone === "bad" ? CircleAlert : TriangleAlert;
  if (u.state === "updated" || u.state === "up_to_date") return CircleCheck;
  if (u.state === "checking") return RefreshCw;
  if (u.state === "verifying") return ShieldCheck;
  if (u.state === "installing") return PackageCheck;
  if (u.state === "ready") return CircleCheck;
  return Download;
}

const STEP_WORDS = { done: "done", current: "in progress", todo: "next" } as const;

/** The install steps (model.installSteps), in order: done (a check mark), the one under way (a spinner; "Restart"
    waits for the close) and the next ones (an empty circle). Words for screen readers: never the icon or colour
    alone. */
function Steps({ steps }: { steps: Step[] }) {
  return (
    <ol className="up-steps" aria-label="Update steps">
      {steps.map(({ id, label, state: st }) => {
        const Icon = st === "done" ? CircleCheck : st === "todo" ? Circle : id === "restart" ? RotateCw : Loader2;
        return (
          <li key={id} className="up-step" data-state={st} aria-current={st === "current" ? "step" : undefined}>
            <Icon aria-hidden="true" className={st === "current" && id !== "restart" ? "up-step__icon up-spin" : "up-step__icon"} />
            <span className="up-step__label">{label}</span>
            <span className="ds-sr-only"> ({STEP_WORDS[st]})</span>
          </li>
        );
      })}
    </ol>
  );
}

export interface UpdateCardViewProps {
  u: UpdateInfo;
  n: Notice;
  /** "ready": seconds before the app closes (the restart), else null */
  left: number | null;
  onAction: (a: NoticeAction) => void;
  /** the card's root (the container makes it inert while a question is open) */
  rootRef?: Ref<HTMLDivElement>;
}

export function UpdateCardView({ u, n, left, onAction, rootRef }: UpdateCardViewProps) {
  const offer = n.actions.includes("install");
  const label: Record<NoticeAction, string> = {
    install: "Install...", later: "Later", retry: "Try again", dismiss: "Dismiss",
    close_now: restarts(u) ? "Restart now" : "Close now",
  };
  const icon: Partial<Record<NoticeAction, LucideIcon>> = { install: Download, retry: RefreshCw, close_now: RotateCw };
  const pct = n.progress == null ? null : Math.round(n.progress * 100);
  return (
    <DsScope ref={rootRef} tooltips={false} className="up-root" data-closing={closing(u) ? "true" : undefined}
      data-wide={offer && u.notes?.trim() ? "true" : undefined}>
      <Card as="section" role="status" aria-live="polite" aria-label="Update" className="up-card" data-tone={n.tone}>
        <CardHeader level={2} icon={headerIcon(u, n)} iconTone={ICON_TONE[n.tone]} title={n.title} description={n.text}
          className="up-card__header" />
        {offer && n.size && (
          <p className="up-size">
            <HardDriveDownload aria-hidden="true" />
            <span className="up-size__label">Download size</span>
            <span className="up-size__value">{n.size}</span>
          </p>
        )}
        {n.steps && <Steps steps={n.steps} />}
        {pct != null && (
          <div role="progressbar" aria-label="Download" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}
            aria-valuetext={n.text} className="up-progress">
            <div className="up-progress__fill" style={{ width: `${pct}%` }} />
          </div>
        )}
        {left != null && left > 0 && (
          <p className="up-countdown">{restarts(u) ? "Restarting" : "Closing"} in {left} s</p>
        )}
        {offer && u.available_version && <ReleaseNotes notes={u.notes} version={u.available_version} />}
        {n.next && (
          <p className="up-next"><ArrowRight aria-hidden="true" /><span><span className="up-next__label">Next step: </span>{n.next}</span></p>
        )}
        {n.details && <p className="up-details"><span className="up-details__label">Details: </span>{n.details}</p>}
        {n.actions.length > 0 && (
          <div className="up-actions">
            {n.actions.map((a) => (
              <Button key={a} type="button" size="sm" icon={icon[a]}
                variant={a === "install" || a === "close_now" ? "primary" : "secondary"} onClick={() => onAction(a)}>
                {label[a]}
              </Button>
            ))}
          </div>
        )}
      </Card>
    </DsScope>
  );
}

