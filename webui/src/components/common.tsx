/* Small shared building blocks (from the prototype's App.tsx / screens.tsx). */
import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { Tone } from "@/bridge/types";

export type Icon = LucideIcon;

export const TONE_TEXT: Record<Tone, string> = { ok: "text-success", info: "text-primary", warn: "text-warning", bad: "text-danger", idle: "text-faint" };
export const TONE_BG: Record<Tone, string> = { ok: "bg-success", info: "bg-primary", warn: "bg-warning", bad: "bg-danger", idle: "bg-faint" };
export const headText = (t: Tone) => (t === "ok" || t === "warn" || t === "bad" ? TONE_TEXT[t] : "");   // as the Qt headline

export function Dot({ tone, className }: { tone: Tone; className?: string }) {
  return <span className={cn("inline-block size-2.5 rounded-full", TONE_BG[tone], className)} />;
}

export function IconWell({ icon: I, tone = "idle" }: { icon: Icon; tone?: Tone }) {
  return (
    <div className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card-2",
      tone !== "idle" && TONE_TEXT[tone])}>
      <I className={cn("size-[18px]", tone === "idle" && "text-muted")} />
    </div>
  );
}

export function Section({ title, icon: I, children, right }: { title: string; icon: Icon; children: ReactNode; right?: ReactNode }) {
  return (
    <Card className="p-4">
      <div className="mb-3 flex items-center gap-2 text-[15px] font-semibold"><I className="size-[18px] text-primary" />{title}
        <span className="ml-auto flex items-center gap-2">{right}</span></div>
      {children}
    </Card>
  );
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <div className="grid grid-cols-[minmax(120px,max-content)_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {rows.map(([k, v]) => <div key={k} className="contents"><span className="text-muted">{k}</span><span className="min-w-0 break-words">{v}</span></div>)}
    </div>
  );
}

export function Missing({ what }: { what: string }) {
  return <div className="rounded-md border border-dashed border-border-strong bg-card-2 px-3 py-6 text-center text-[13px] text-muted">{what}</div>;
}

export const yes = (b: boolean | null | undefined, y = "Yes", n = "No") => (b ? y : n);
export const human = (k: string) => k.replace(/_/g, " ").replace(/\bpx\b/, "(px)").replace(/\bs\b$/, "(s)").replace(/^./, (c) => c.toUpperCase());
export const num = (v: unknown) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : v == null ? "-" : String(v));
export const field = "h-8 rounded-md border border-border bg-card-2 px-2 text-[13px] outline-none focus:border-primary/60";
