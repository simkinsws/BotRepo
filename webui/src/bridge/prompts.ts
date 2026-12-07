/* The prompt queue and its rules (pure; unit-tested in tests/prompts.test.ts).
   - ONE modal at a time, in arrival order. "prompt_closed" removes a prompt wherever it is in the queue.
   - Python prompts are answered with the command prompt.answer; LOCAL prompts (the page's own confirmations, e.g.
     "Remove both edges?") resolve in the page and never reach Python.
   - Nothing here answers by itself: no timeout answer, no default answer. */
import type { Prompt, PromptButton, PromptId } from "./types";

export interface Entry {
  prompt: Prompt;
  local: ((key: string | null, text?: string) => void) | null;
  busy: boolean;                 // an answer was sent, waiting for the reply
  error: string | null;          // the app refused the answer (shown in the modal)
}

export const MAX_QUEUE = 50;

export class PromptQueue {
  private items: Entry[] = [];
  private listeners = new Set<() => void>();

  /** Adds a prompt. A prompt whose id is already queued is updated in place (same position). False if dropped. */
  add(prompt: Prompt, local: Entry["local"] = null): boolean {
    const i = this.items.findIndex((e) => e.prompt.id === prompt.id && !!e.local === !!local);
    if (i >= 0) {
      this.set(this.items.map((e, j) => (j === i ? { ...e, prompt, error: null } : e)));
      return true;
    }
    if (this.items.length >= MAX_QUEUE) return false;
    this.set([...this.items, { prompt, local, busy: false, error: null }]);
    return true;
  }

  /** "prompt_closed" (Python prompts only) or an accepted answer. True if something was removed. */
  close(id: PromptId, local = false): boolean {
    const next = this.items.filter((e) => !(e.prompt.id === id && !!e.local === local));
    if (next.length === this.items.length) return false;
    this.set(next);
    return true;
  }

  mark(id: PromptId, busy: boolean, error: string | null) {
    if (!this.items.some((e) => e.prompt.id === id && !e.local)) return;
    this.set(this.items.map((e) => (e.prompt.id === id && !e.local ? { ...e, busy, error } : e)));
  }

  current(): Entry | null { return this.items[0] ?? null; }
  all(): Entry[] { return this.items; }
  subscribe = (l: () => void) => { this.listeners.add(l); return () => { this.listeners.delete(l); }; };

  private set(items: Entry[]) {
    this.items = items;
    for (const l of [...this.listeners]) l();
  }
}

/** A button the modal may focus first: never a destructive one, and in a confirm never the primary (starting) one. */
export function mayFocusFirst(p: Prompt, b: PromptButton): boolean {
  return b.role !== "destructive" && !(p.kind === "confirm" && b.role === "primary");
}

/** The key of the button that gets the focus when the prompt opens, or null (then the dialog itself has the focus
    and Enter does nothing). Order: default_key if allowed, the cancel button, a secondary button, any allowed one. */
export function initialFocusKey(p: Prompt): string | null {
  const def = p.buttons.find((b) => b.key === p.default_key);
  if (def && mayFocusFirst(p, def)) return def.key;
  for (const role of ["cancel", "secondary"] as const) {
    const b = p.buttons.find((x) => x.role === role);
    if (b) return b.key;
  }
  return p.buttons.find((b) => mayFocusFirst(p, b))?.key ?? null;
}

/** Escape or the close button: the cancel button's key, else null ("no answer chosen"). */
export function escapeKey(p: Prompt): string | null {
  return p.buttons.find((b) => b.role === "cancel")?.key ?? null;
}
