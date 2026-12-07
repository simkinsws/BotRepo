/* Shared parts of the calibration and Monster Wizard screens: the merged channel state, the full-window panel (with the
   emergency stop and the F12 notice in its header), the message box, settings fields and a progress bar. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, Info, Loader2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { EstopBar, useCtl } from "@/components/controls";
import { act, prompts, send, subscribe } from "@/bridge/client";
import { useApp } from "@/bridge/hooks";
import type { Reply } from "@/bridge/types";
import { cn } from "@/lib/utils";
import { incomplete, merge, spinInput, type Kind, type Msg, type Spin } from "./model";

/** The screen's state as the page knows it: every push on the channel merged (model.merge). A copy that lacks the
    full state (page loaded after the open) asks the app for it once. Back at the map chooser = closed. */
export function useScreenState<T extends { open: boolean }>(kind: Kind): T {
  const [s, setS] = useState<T>({ open: false } as T);
  const asked = useRef(0);
  useEffect(() => subscribe(kind, (p) => setS((prev) => merge(kind, prev, p)), { replay: true }), [kind]);
  useEffect(() => {
    if (!incomplete(kind, s) || Date.now() - asked.current < 3000) return;
    asked.current = Date.now();
    void send(`${kind}.state`);
  }, [kind, s]);
  const app = useApp();
  useEffect(() => { if (app?.phase === "choose_map") setS({ open: false } as T); }, [app?.phase]);
  return s;
}

/** One command of this screen; a refusal shows the app's reason as a toast. */
export const run = (kind: Kind, label: string, name: string, args?: Record<string, unknown>): Promise<Reply> =>
  act(label, `${kind}.${name}`, args);

/* The screens cover the whole window (the dialogs were modal). The emergency stop and the F12 notice stay in the
   header. Focus is kept inside the panel (the covered screens are not reachable with Tab) unless a prompt is open,
   which keeps its own focus. */
export function Panel({ title, subtitle, busy, onClose, closeLabel, children }: {
  title: string; subtitle?: string; busy?: boolean; onClose: () => void; closeLabel: string; children: ReactNode;
}) {
  const root = useRef<HTMLDivElement>(null);
  const latched = !!useCtl()?.latched;
  useEffect(() => {
    root.current?.focus();
    const keep = (ev: FocusEvent) => {
      const r = root.current, main = document.getElementById("app-main");
      if (!r || prompts.all().length || !(ev.target instanceof Node) || !main?.contains(ev.target)) return;
      r.focus();
    };
    document.addEventListener("focusin", keep);
    return () => document.removeEventListener("focusin", keep);
  }, []);
  return (
    <div ref={root} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title}
      className="fixed inset-0 z-30 flex flex-col bg-background outline-none">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-border bg-sidebar px-3 py-2">
        <div className="min-w-0">
          <div className="truncate text-[16px] font-bold leading-tight">{title}</div>
          {subtitle && <div className="truncate text-[12px] text-muted">{subtitle}</div>}
        </div>
        {busy && <span className="flex items-center gap-1.5 text-[12px] text-muted"><Loader2 className="size-3.5 animate-spin" />Working...</span>}
        <div className="ml-auto flex items-center gap-2">
          <EstopBar latched={latched} />
          <Button size="sm" variant="ghost" onClick={onClose} title={closeLabel} aria-label={closeLabel}><X />Close</Button>
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col">{children}</div>
    </div>
  );
}

/** The result box: the app's latest message (an error in the warning colour). */
export function MessageBox({ msg, className, placeholder }: { msg: Msg | null | undefined; className?: string; placeholder?: string }) {
  if (!msg && !placeholder) return null;
  const I = msg?.error ? AlertTriangle : Info;
  return (
    <div role="status" aria-live="polite" className={cn("flex max-h-[170px] gap-2 overflow-y-auto rounded-lg border px-3 py-2 text-[13px]",
      msg?.error ? "border-warning/45 bg-warning/8 text-warning" : "border-border bg-card-2 text-foreground/90", className)}>
      <I className={cn("mt-0.5 size-4 shrink-0", !msg?.error && "text-primary")} />
      <div className={cn("min-w-0 whitespace-pre-wrap break-words", !msg && "text-faint")}>{msg?.text ?? placeholder}</div>
    </div>
  );
}

export function Choice({ value, options, onChange, disabled, label, placeholder, className }: {
  value: string | null | undefined; options: [string, string][]; onChange: (v: string) => void; disabled?: boolean;
  label: string; placeholder?: string; className?: string;
}) {
  return (
    <Select value={value ?? undefined} onValueChange={(v) => { if (v !== value) onChange(v); }} disabled={disabled || !options.length}>
      <SelectTrigger aria-label={label} title={options.find(([k]) => k === value)?.[1]}
        className={cn("min-w-0 font-normal [&>span]:min-w-0 [&>span]:truncate [&>svg]:shrink-0", className)}><SelectValue placeholder={placeholder} /></SelectTrigger>
      <SelectContent>{options.map(([k, t]) => <SelectItem key={k} value={k}>{t}</SelectItem>)}</SelectContent>
    </Select>
  );
}

/** A number box: the app's value; a typed value is sent on Enter or when the box loses focus (only when valid). */
export function SpinField({ value, spin, onCommit, disabled, label }: {
  value: number | undefined; spin: Spin | undefined; onCommit: (v: number) => void; disabled?: boolean; label: string;
}) {
  const fmt = (v: number | undefined) => (v == null || !spin ? "" : v.toFixed(spin[3]));
  const [text, setText] = useState(fmt(value));
  const [editing, setEditing] = useState(false);
  useEffect(() => { if (!editing) setText(fmt(value)); }, [value, editing]);   // eslint-disable-line react-hooks/exhaustive-deps
  const commit = (typed: string) => {                 // the box's own text (the latest keystroke may not be rendered yet)
    setEditing(false);
    const v = spin ? spinInput(typed, spin) : null;
    if (v == null || v === value) { setText(fmt(value)); return; }
    onCommit(v);
  };
  return (
    <input type="number" aria-label={label} value={text} disabled={disabled || !spin} min={spin?.[0]} max={spin?.[1]} step={spin?.[2]}
      onFocus={() => setEditing(true)} onChange={(e) => setText(e.target.value)} onBlur={(e) => commit(e.currentTarget.value)}
      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); (e.target as HTMLInputElement).blur(); } }}
      className="h-8 w-28 rounded-md border border-border bg-card-2 px-2 text-[13px] text-foreground outline-none focus:border-primary/60 disabled:text-muted" />
  );
}

export function Progress({ value, max, label }: { value: number; max: number; label: string }) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value}
      className="h-3 w-full overflow-hidden rounded-full border border-border bg-card-2">
      <div className="h-full bg-primary transition-[width]" style={{ width: `${pct}%` }} />
    </div>
  );
}

/** The page's own text question in the prompt modal (as the developer window's name box). Resolves null on Cancel. */
let askSeq = 0;
export function askText(title: string, text: string, label: string, maxLen: number): Promise<string | null> {
  return new Promise((resolve) => {
    const ok = prompts.add({
      id: `calib-ask-${++askSeq}`, kind: "text", title, text, default_key: "cancel", timeout_s: null,
      input: { label, value: "", max_len: maxLen },
      buttons: [{ key: "cancel", label: "Cancel", role: "cancel" }, { key: "ok", label: "Add", role: "primary" }],
    }, (key, t) => resolve(key === "ok" ? (t ?? "") : null));
    if (!ok) resolve(null);
  });
}
