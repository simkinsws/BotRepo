/* Toasts: short notices (channel "notify" and refused commands). Information only: a toast never asks anything and
   never answers anything. Bounded; the oldest goes first. Pure (unit-tested). */
import type { Notify, NotifyLevel } from "./types";

export interface Toast extends Notify { id: number; at: number }

export const MAX_TOASTS = 5;
/** how long a toast stays (ms); the user can close it earlier */
export const TOAST_MS: Record<NotifyLevel, number> = { info: 6000, success: 6000, warning: 12000, error: 20000 };

export class ToastStore {
  private items: Toast[] = [];
  private next = 1;
  private listeners = new Set<() => void>();

  add(n: Notify, now = Date.now()): number {
    const t: Toast = { ...n, id: this.next++, at: now };
    this.set([...this.items, t].slice(-MAX_TOASTS));
    return t.id;
  }
  remove(id: number) {
    if (this.items.some((t) => t.id === id)) this.set(this.items.filter((t) => t.id !== id));
  }
  all(): Toast[] { return this.items; }
  subscribe = (l: () => void) => { this.listeners.add(l); return () => { this.listeners.delete(l); }; };

  private set(items: Toast[]) {
    this.items = items;
    for (const l of [...this.listeners]) l();
  }
}
