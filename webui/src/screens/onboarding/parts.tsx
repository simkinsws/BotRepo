/* Small shared parts of the wizard's steps (DS1): the annotated examples, the readiness rows, the calibration message
   and a few notes. Visual values come only from the design-system tokens (onboarding.css). */
import type { ReactNode } from "react";
import { CircleCheck, CircleX, Info, Loader2, TriangleAlert, Wrench, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge, type BadgeTone } from "@/components/ui/badge";
import { AlertBanner } from "@/components/ui/feedback";
import type { Msg } from "@/screens/calibration/model";
import { EXAMPLES, STATUS_TEXT, exampleSrc, fixOf, type Item, type ItemStatus, type StepId } from "./model";

export const STATUS_TONE: Record<ItemStatus, BadgeTone> = { ready: "success", action_required: "warning", unavailable: "neutral", not_verified: "info" };

/** The annotated examples of a part (W1 pictures: GAME IMAGES, owner-managed distribution gate). `highlight`: the
    incorrect example that matches a refusal, shown first and marked. */
export function Examples({ ids, highlight, title = "Examples", wide }: { ids: string[]; highlight?: string | null; title?: string; wide?: boolean }) {
  const order = highlight && ids.includes(highlight) ? [highlight, ...ids.filter((i) => i !== highlight)] : ids;
  return (
    <section className="ob-examples" data-wide={wide ? "true" : undefined} aria-label={title}>
      <h3 className="ob-examples__title">{title}</h3>
      <ul className="ob-examples__list">
        {order.map((id) => {
          const e = EXAMPLES[id]; if (!e) return null;
          const Mark = e.ok ? CircleCheck : CircleX;
          return (
            <li key={id} className="ob-example" data-ok={e.ok ? "true" : "false"} data-match={id === highlight ? "true" : undefined}>
              <img src={exampleSrc(id)} alt={`${e.ok ? "Correct" : "Incorrect"} example: ${e.caption}`} className="ob-example__img" loading="lazy" />
              <div className="ob-example__text">
                <span className="ob-example__mark"><Mark aria-hidden="true" />{e.ok ? "Right" : "Wrong"}</span>
                <span>{e.caption}</span>
                {id === highlight && <span className="ob-example__match">Like your selection</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** One readiness item: status, its plain reason, and "Fix this" when a step can fix it. */
export function ItemRow({ item, onFix, fixLabel }: { item: Item; onFix?: (s: StepId) => void; fixLabel?: (s: StepId) => string }) {
  const fix = fixOf(item);
  return (
    <li className="ob-item" data-status={item.status}>
      <div className="ob-item__head">
        <span className="ob-item__label">{item.label}</span>
        {item.level !== "mandatory" && <span className="ob-item__level">{item.level === "recommended" ? "Recommended" : "Optional"}</span>}
        <StatusBadge tone={STATUS_TONE[item.status]} size="sm">{STATUS_TEXT[item.status]}</StatusBadge>
      </div>
      {item.reason && <div className="ob-item__reason">{item.reason}</div>}
      {item.advisory && <div className="ob-item__meta">{item.advisory}</div>}
      {item.scope === "profile" && <div className="ob-item__meta">Checked on your saved setup; the live check follows once your map is open.</div>}
      {fix && onFix && <Button size="sm" variant="secondary" icon={Wrench} className="ob-item__fix" onClick={() => onFix(fix)}>
        {fixLabel ? fixLabel(fix) : "Fix this"}</Button>}
    </li>
  );
}

export function ItemList({ items, onFix, fixLabel, empty }: { items: Item[]; onFix?: (s: StepId) => void; fixLabel?: (s: StepId) => string; empty?: string }) {
  if (!items.length) return empty ? <p className="ob-muted">{empty}</p> : null;
  return <ul className="ob-items">{items.map((i) => <ItemRow key={i.id} item={i} onFix={onFix} fixLabel={fixLabel} />)}</ul>;
}

/** The calibration flow's latest message: a refusal (error) prominently, anything else as a note. */
export function CalibMessage({ msg, children }: { msg: Msg | null | undefined; children?: ReactNode }) {
  if (!msg) return null;
  return msg.error
    ? <AlertBanner tone="warning" icon={TriangleAlert} role="alert" className="ob-msg"><div className="ob-msg__text">{msg.text}{children}</div></AlertBanner>
    : <AlertBanner tone="info" icon={Info} role="status" className="ob-msg"><div className="ob-msg__text">{msg.text}{children}</div></AlertBanner>;
}

export function Note({ icon: I = Info, tone = "info", children }: { icon?: LucideIcon; tone?: "info" | "warning" | "accent"; children: ReactNode }) {
  return <AlertBanner tone={tone} icon={I} role="note" className="ob-note"><div>{children}</div></AlertBanner>;
}

export function Busy({ text }: { text: string }) {
  return <span className="ob-busy" role="status"><Loader2 aria-hidden="true" className="ob-spin" />{text}</span>;
}

/** A numbered instruction list. */
export function Steps({ children }: { children: ReactNode }) {
  return <ol className="ob-howto">{children}</ol>;
}
