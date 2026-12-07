/* Toasts (channel "notify" and refused commands): information only, never a question or an answer. */
import { useEffect } from "react";
import { AlertTriangle, CircleCheck, CircleX, Info, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { toasts as store } from "@/bridge/client";
import { useToasts } from "@/bridge/hooks";
import { TOAST_MS, type Toast } from "@/bridge/toasts";
import type { NotifyLevel } from "@/bridge/types";
import type { Icon } from "./common";

const LOOK: Record<NotifyLevel, [Icon, string]> = {
  info: [Info, "border-primary/45 text-primary"], success: [CircleCheck, "border-success/45 text-success"],
  warning: [AlertTriangle, "border-warning/50 text-warning"], error: [CircleX, "border-danger/55 text-danger"],
};

export function Toaster() {
  const items = useToasts();
  if (!items.length) return null;
  return (
    <div className="pointer-events-none fixed right-2 top-2 z-40 flex w-[min(340px,calc(100%-16px))] flex-col gap-1.5" aria-live="polite" role="status">
      {items.map((t) => <ToastCard key={t.id} t={t} />)}
    </div>
  );
}

function ToastCard({ t }: { t: Toast }) {
  useEffect(() => { const id = setTimeout(() => store.remove(t.id), TOAST_MS[t.level]); return () => clearTimeout(id); }, [t.id, t.level]);
  const [I, cls] = LOOK[t.level];
  return (
    <div className={cn("pointer-events-auto flex items-start gap-2 rounded-lg border bg-card/95 px-3 py-2 shadow-xl backdrop-blur", cls)}>
      <I className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">
        {t.title && <div className="text-[13px] font-semibold leading-snug">{t.title}</div>}
        {t.text && <div className="whitespace-pre-line break-words text-[12.5px] leading-snug text-foreground/85">{t.text}</div>}
      </div>
      <button type="button" tabIndex={-1} aria-label="Dismiss" onClick={() => store.remove(t.id)}
        className="-mr-1 rounded p-0.5 text-muted hover:text-foreground"><X className="size-3.5" /></button>
    </div>
  );
}
