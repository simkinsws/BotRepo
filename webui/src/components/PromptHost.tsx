/* The modal for prompts (channel "prompt") and the page's own confirmations.
   - ONE modal at a time (the queue's first entry); the rest of the page is inert meanwhile.
   - Focus is trapped in the dialog. An answer needs a click, or Enter on a focused button. Space, Enter in the text
     field, a held (repeating) key and anything in the first ARM_MS after the dialog opens do nothing.
   - Escape and the close button answer with the cancel button's key (or null). The backdrop does nothing.
   - The first focus is never a destructive button, and in a confirm never the primary (starting) one.
   - No answer is ever given by the page itself: a timeout only shows a countdown; Python closes the prompt.
   - The emergency stop stays reachable below the dialog (mouse only, outside the Tab order). */
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { AlertTriangle, CircleHelp, CircleX, Info, ListChecks, TextCursorInput, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PRODUCT_NAME } from "@/lib/brand";
import { cn } from "@/lib/utils";
import { answerPrompt } from "@/bridge/client";
import { usePrompts, useNow } from "@/bridge/hooks";
import { escapeKey, initialFocusKey, type Entry } from "@/bridge/prompts";
import type { ButtonRole, PromptKind } from "@/bridge/types";
import type { Icon } from "./common";

export const ARM_MS = 400;
/* elements outside the modal that become inert while it is open */
export const INERT_IDS = ["app-main", "app-plugins"];

const KIND: Record<PromptKind, [Icon, string]> = {
  info: [Info, "text-primary"], warning: [AlertTriangle, "text-warning"], error: [CircleX, "text-danger"],
  confirm: [CircleHelp, "text-primary"], choice: [ListChecks, "text-primary"], text: [TextCursorInput, "text-primary"],
};
const VARIANT: Record<ButtonRole, "primary" | "danger" | "default"> = { primary: "primary", destructive: "danger", secondary: "default", cancel: "default" };

export function PromptHost({ footer }: { footer?: ReactNode }) {
  const items = usePrompts();
  const e = items[0] ?? null;
  const open = e !== null;
  useEffect(() => {
    const els = INERT_IDS.map((id) => document.getElementById(id)).filter((x): x is HTMLElement => !!x);
    els.forEach((el) => (open ? el.setAttribute("inert", "") : el.removeAttribute("inert")));
    return () => els.forEach((el) => el.removeAttribute("inert"));
  }, [open]);
  if (!e) return null;
  return <PromptModal key={`${e.local ? "page" : "app"}:${String(e.prompt.id)}`} e={e} more={items.length - 1} footer={footer} />;
}

function PromptModal({ e, more, footer }: { e: Entry; more: number; footer?: ReactNode }) {
  const p = e.prompt;
  const box = useRef<HTMLDivElement>(null);
  const [text, setText] = useState(p.input?.value ?? "");
  const [armed, setArmed] = useState(false);
  const [openedAt] = useState(Date.now);
  const now = useNow(1000);

  useEffect(() => { const t = setTimeout(() => setArmed(true), ARM_MS); return () => clearTimeout(t); }, []);
  useEffect(() => {                                            // first focus (see the rules above)
    const root = box.current; if (!root) return;
    const input = root.querySelector<HTMLInputElement>("input[data-prompt-input]");
    if (input) { input.focus(); return; }
    const k = initialFocusKey(p);
    const b = k == null ? null : [...root.querySelectorAll<HTMLButtonElement>("button[data-key]")].find((x) => x.dataset.key === k);
    (b ?? root).focus();
    // only when the prompt opens
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {                                            // focus never leaves the dialog
    const keep = (ev: FocusEvent) => { const root = box.current; if (root && ev.target instanceof Node && !root.contains(ev.target)) root.focus(); };
    document.addEventListener("focusin", keep);
    return () => document.removeEventListener("focusin", keep);
  }, []);
  useEffect(() => {                                            // a disabled (sending) button dropped the focus
    const root = box.current;
    if (!e.busy && root && !root.contains(document.activeElement)) root.focus();
  }, [e.busy]);

  const answer = (key: string | null) => {
    if (!armed || e.busy) return;
    void answerPrompt(e, key, p.input && key !== null ? text.slice(0, p.input.max_len) : undefined);
  };

  const onKeyDown = (ev: KeyboardEvent<HTMLDivElement>) => {
    const t = ev.target as HTMLElement;
    if (ev.key === "Escape") {
      ev.preventDefault(); ev.stopPropagation();
      if (!ev.repeat) answer(escapeKey(p));
    } else if (ev.key === "Enter") {
      // a held Enter, or Enter outside a button (text field, dialog), never answers
      if (ev.repeat || t.tagName !== "BUTTON" || !armed) ev.preventDefault();
    } else if (ev.key === " " && t.tagName === "BUTTON") {
      ev.preventDefault();                                      // only a click or Enter answers
    } else if (ev.key === "Tab") {
      const root = box.current; if (!root) return;
      const f = [...root.querySelectorAll<HTMLElement>("button:not([disabled]), input:not([disabled])")];
      if (!f.length) { ev.preventDefault(); return; }
      const i = f.indexOf(document.activeElement as HTMLElement);
      const j = ev.shiftKey ? (i <= 0 ? f.length - 1 : i - 1) : (i < 0 || i === f.length - 1 ? 0 : i + 1);
      ev.preventDefault(); f[j].focus();
    }
  };
  const onKeyUp = (ev: KeyboardEvent<HTMLDivElement>) => {
    if (ev.key === " " && (ev.target as HTMLElement).tagName === "BUTTON") ev.preventDefault();
  };

  const [KI, kcls] = KIND[p.kind];
  const left = p.timeout_s != null ? Math.max(0, Math.ceil(p.timeout_s - (now - openedAt) / 1000)) : null;
  const buttons = p.buttons.length ? p.buttons : null;
  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-black/60" onMouseDown={(ev) => { if (ev.target === ev.currentTarget) ev.preventDefault(); }}>
      <div className="flex min-h-0 flex-1 items-center justify-center p-3" onMouseDown={(ev) => { if (ev.target === ev.currentTarget) ev.preventDefault(); }}>
        <div ref={box} role={p.kind === "error" || p.kind === "warning" ? "alertdialog" : "dialog"} aria-modal="true"
          aria-labelledby="prompt-title" aria-describedby="prompt-text" tabIndex={-1} onKeyDown={onKeyDown} onKeyUp={onKeyUp}
          className="flex max-h-full w-full max-w-[480px] flex-col rounded-xl border border-border-strong bg-card shadow-2xl outline-none">
          <div className="flex items-start gap-2.5 px-4 pt-3.5">
            <KI className={cn("mt-0.5 size-5 shrink-0", kcls)} />
            <h2 id="prompt-title" className="min-w-0 flex-1 text-[15.5px] font-bold leading-snug">{p.title || PRODUCT_NAME}</h2>
            <button type="button" aria-label="Close (same as Cancel)" title="Close (same as Cancel)" disabled={e.busy}
              onClick={() => answer(escapeKey(p))}
              className="-mr-1 rounded-md p-1 text-muted hover:bg-card-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60">
              <X className="size-4" /></button>
          </div>
          <div className="min-h-0 overflow-y-auto px-4 pt-2">
            <div id="prompt-text" className="whitespace-pre-line break-words text-[13.5px] leading-relaxed text-foreground/90">{p.text}</div>
            {p.input && (
              <label className="mt-3 flex flex-col gap-1 text-[12.5px] text-muted">{p.input.label}
                <input data-prompt-input value={text} maxLength={p.input.max_len} disabled={e.busy} onChange={(ev) => setText(ev.target.value)}
                  spellCheck={false} autoComplete="off"
                  className="h-9 rounded-md border border-border bg-card-2 px-2.5 text-[13.5px] text-foreground outline-none focus:border-primary/60" />
              </label>
            )}
            {e.error && <div role="alert" className="mt-2 text-[12.5px] text-warning">Not accepted: {e.error}</div>}
            {(left != null || more > 0 || e.busy) && (
              <div className="mt-2 flex flex-wrap gap-x-3 text-[11.5px] text-faint">
                {e.busy && <span>Sending your answer...</span>}
                {left != null && <span>{left > 0 ? `This question closes in ${left} s` : "Closing..."}</span>}
                {more > 0 && <span>{more} more waiting</span>}
              </div>
            )}
          </div>
          <div className="flex flex-wrap justify-end gap-2 px-4 pb-3.5 pt-3">
            {buttons ? buttons.map((b) => (
              <Button key={b.key} data-key={b.key} type="button" size="sm" variant={VARIANT[b.role]} disabled={e.busy}
                aria-disabled={!armed} onClick={() => answer(b.key)}>{b.label}</Button>
            )) : (
              <Button data-key="" type="button" size="sm" disabled={e.busy} aria-disabled={!armed} onClick={() => answer(escapeKey(p))}>Close</Button>
            )}
          </div>
        </div>
      </div>
      {footer && <div className="shrink-0 border-t border-border bg-background/95 px-3 py-2">{footer}</div>}
    </div>
  );
}
